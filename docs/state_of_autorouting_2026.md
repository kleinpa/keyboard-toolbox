# The State of Deterministic PCB Autorouting in 2026 (For Parametric Keyboards)

## 1. Executive Summary

If your goal is **`bazel build //mk3:routed_gerbers`**—where a pure function maps a parametric `Keyboard` `spec.json` to a DRC-clean, reproducible, human-grade 2-layer `.kicad_pcb` with **byte-for-byte identical copper across runs and machines**—the 2026 PCB autorouting landscape splits sharply in two:

1. **General-purpose off-the-shelf autorouters still struggle with strict determinism, aesthetics, or local hermeticity.**
   * The biggest hype wave of 2023–2026 (**cloud RL / AI layout engines** like Quilter and DeepPCB) went in the *exact opposite* direction of reproducible Bazel builds: proprietary SaaS APIs, stochastic Monte-Carlo / reinforcement-learning rollouts, per-board cloud queues, and zero offline reproducibility.
   * Classic open-source maze/push-and-shove routers (**Freerouting v2.x**) remain viable locally via Specctra `.dsn`/`.ses`, can be *mostly* tamed into determinism (`-mt 1` + sequential item selection), and handle 2-layer keyboards easily—but require a JVM, lose KiCad design-rule nuances across `.dsn` translation, and produce unmistakably "autorouted" diagonal spaghetti unless heavily constrained.
   * Newer open-source code-first routers—most notably **`@tscircuit/capacity-autorouter`** (MIT, deterministic hypergraph + successive-approximation pipeline) and **`OrthoRoute`** (open-source GPU PathFinder for KiCad)—prove modern deterministic routing algorithms work, though each targets a different niche (Node/TS rectangular boards vs. 6+ layer Manhattan backplanes).
2. **Parametric keyboards are *not* general PCBs—they are 90% structured geometry and 10% unstructured MCU fanout.**
   * A board like `flitter` (`mk2`, `mk3a`, `mk3s`, `mk3r`) has a **known circuit topology** (`Rows × Cols` switch-diode matrix + one onboard MCU island + one USB-C island) and **free GPIO pin permutability** (firmware `info.json` is generated *from* the board, so pins can be assigned to untangle ratsnests before routing even starts).
   * In 2026, the cleanest, most deterministic way to route a board like `flitter` inside a hermetic Python/Bazel pipeline is a **hybrid 3-tier architecture**:
     1. **Procedural rigid micro-routing** inside `PcbSection` (~65% of pads: `SW → Diode`, `USB-C → CC/ESD`, `RP2040/STM32 → crystal/flash/decoupling`),
     2. **Topological 2-layer river/daisy-chain routing** across the key matrix (~25% of pads: columns on `F.Cu`, rows on `B.Cu`, zero vias),
     3. **Deterministic negotiated-congestion (PathFinder A\*) or seeded `.dsn` solver** for the remaining ~18–25 MCU neck traces (~10% of pads).

---

## 2. What "Deterministic" Actually Means in a Build System

In EDA marketing, "automated" often gets conflated with "deterministic." For a `rules_kicad` + `keyboard-toolbox` Bazel pipeline, determinism has four strict requirements:

| Requirement | Why It Matters for `flitter` / `keyboard-toolbox` | What Breaks It in Typical Routers |
| :--- | :--- | :--- |
| **1. Bitwise Reproducibility** | Running `bazel build` on your laptop today and on an Ubuntu GitHub Actions runner next year must emit identical `(segment ...)` and `(via ...)` S-expressions. | Multi-threaded race conditions, wall-clock timeouts (`stop after 60s`), unseeded RNGs, hash-set iteration order. |
| **2. Offline / Hermetic Execution** | Runs inside Linux `linux-sandbox` with `BypassSandbox: false` (no network, no GUI X11 server, no running KiCad IPC socket). | Cloud SaaS routers (DeepPCB, Quilter), KiCad 9/10 IPC API plugins requiring a live GUI/server process. |
| **3. Stability Under Small Tweaks** | Shifting pinky stagger by `0.5 mm` or splay by `1°` shouldn't cause the router to flip the entire board topology upside down. | Chaotic rip-up-and-reroute ordering where a `0.01 mm` cost tie-break cascades across every net. |
| **4. DRC & Manufacturing Cleanliness** | Must pass `kicad-cli pcb drc --severity-error` (JLCPCB 2-layer rules: `≥0.127 mm` track/space, `0.3 mm / 0.6 mm` vias, clean `GND` pour islands). | Grid routers that ignore non-orthogonal rotated switch courtyards or slice the `B.Cu` ground plane into disconnected islands. |

---

## 3. Survey of the 2026 PCB Autorouting Ecosystem

### 3.1 Freerouting v2.x (Open Source, Java, Specctra `.dsn` / `.ses`)
Freerouting has seen active maintenance through 2024–2026 (CLI mode, JSON config profiles, headless Docker/JAR releases, KiCad plugin updates), and you already used its `.ses` output once on `flitter` `mk1` (`quine-mk1-main.ses`).

* **How it works:** 45°/any-angle shape-based push-and-shove maze router with rip-up-and-reroute passes over Specctra `.dsn` geometry.
* **Can it be made deterministic?** *Mostly, with care:*
  * Pass `-mt 1` (single thread—multi-threaded post-optimization is non-deterministic),
  * Force sequential/prioritized item selection (`-is sequential`) rather than randomized selection,
  * Bound pass count (`-mp 20`) instead of wall-clock timeout,
  * Note: Standard KiCad has **still** not added headless `kicad-cli pcb export dsn` / `import ses` commands in KiCad 10! To run Freerouting headlessly in Bazel without `pcbnew`, you have to emit `.dsn` and parse `.ses` yourself in Python (fortunately both are S-expressions, ~350 LOC).
* **Strengths for your boards:** Handles arbitrary key splay angles (`51°` on `flitter mk3`) natively because it is shape-based rather than locked to a Manhattan grid. Easily finishes a 42-key 2-layer board in ~5–15 seconds.
* **Weaknesses:** Requires a headless JRE (`java -jar freerouting.jar`); produces long wandering traces that chop up 2-layer ground pours unless you pre-route decoupling caps and power first; slight JDK/version upgrades can shift tie-breaking.

### 3.2 `@tscircuit/capacity-autorouter` (Open Source, MIT, TypeScript)
The most interesting new open-source router built in 2024–2026 is `tscircuit`'s **`capacity-autorouter`**.

* **How it works:** Instead of routing one trace at a time until it gets stuck, it runs a **deterministic multi-stage pipeline** over a JSON problem spec (`SimpleRouteJson`): spatial subdivision into capacity regions, **hypergraph** multi-terminal net modeling, global channel capacity allocation, layer assignment, escape routing, and octilinear geometric refinement.
* **Determinism:** **100% deterministic by design**—`tscircuit` uses it in CI for SVG/PCB snapshot regression tests. Zero randomness, zero wall-clock cutoffs.
* **Strengths for your boards:** Clean modern JSON input/output (`obstacles`, `connections`, `bounds`, `layerCount: 2`)—trivial to shell out to via Node/Bun or translate to KiCad `(segment ...)` / `(via ...)` via `sexpdata`.
* **Weaknesses:** Built primarily around axis-aligned rectangular obstacles (`Boxes`). On an ergonomic board like `flitter` where half the board is rotated `±25.5°` and thumb keys sit on an `R=90 mm` arc, axis-aligned bounding boxes inflate rotated switch pad keepouts and waste diagonal routing channels between tilted keys.

### 3.3 `OrthoRoute` & FPGA-Style PathFinder Routers (Open Source, Python/CUDA)
Released as an open-source KiCad plugin by Brian Benchoff, **`OrthoRoute`** brought the classic FPGA **PathFinder negotiated-congestion algorithm** to KiCad using CuPy/CUDA.

* **How it works:** Discretizes the board into a uniform 3D lattice (`X × Y × Layers`), assigns strict directional preferences per layer (e.g. Layer 1 North-South, Layer 2 East-West), routes all nets simultaneously allowing overlaps on pass 1, and iteratively increases the historical congestion penalty on over-subscribed grid edges until overlaps drop to zero.
* **Strengths:** Mathematically elegant, converges reliably on dense bus fanouts, and when run single-threaded on CPU with fixed net ordering, PathFinder is **100% deterministic**.
* **Weaknesses of `OrthoRoute` specifically for `flitter`:** `OrthoRoute` is built for 6-to-12-layer dense Manhattan backplanes with blind/buried vias and requires KiCad's live IPC API + an NVIDIA GPU. On a **2-layer** board (`F.Cu` + `B.Cu`) with through-hole switch pins punching through *both* layers and rotated key angles, pure Manhattan grid routing creates jagged staircases and starves the ground pour.
* **What to steal from it:** The **PathFinder negotiated-congestion algorithm itself**—applied not to a dumb pixel grid, but to a **45°/any-angle visibility graph** (or coarse topological triangulation) in pure Python!

### 3.4 Topological / Rubber-Band Routers (`TopoR`, Talweg / Delaunay Triangulation)
Historically popularized by Eremex **TopoR** (and academic papers based on Maley/Dai/Leiserson rubber-band sketches over constrained Delaunay triangulations):

* **How it works:** Treats pads and obstacles as pins on a 2D sheet, computes a **Constrained Delaunay Triangulation (CDT)** of free space, routes nets as topological paths through triangle edges (tracking *which side* of each pin a wire passes, rather than fixed X/Y coordinates), and pulls the wires taut like rubber bands around circular clearances—producing smooth arcs and direct diagonal lines.
* **Why it's famous in the ergonomic keyboard community:** Splayed keyboards (`Corne`, `Dactyl`, `Flitter`, `KLOR`) have non-orthogonal key columns. Topological routing naturally flows along the `25.5°` splay angle of each hand without fighting a 0°/45°/90° Manhattan grid!
* **2026 Status:** Commercial `TopoR` effectively stagnated and has no Linux/Bazel CLI story; no mature turnkey open-source Python topological router package exists on PyPI yet, though building a 2-layer CDT rubber-band router on top of `scipy.spatial.Delaunay` / `shapely` is surprisingly approachable (~800–1,200 LOC) for low-net-count boards (<100 nets).

### 3.5 Cloud AI / RL Routers (`DeepPCB`, `Quilter`) & Commercial Code-First EDA (`JITX`)
* **`Quilter` & `DeepPCB`:** Physics-aware RL agents running on massive cloud GPU clusters. Impressive for turning an unrouted 6-layer STM32H7 carrier board around overnight, **completely unsuitable** for `keyboard-toolbox`: closed-source SaaS, non-deterministic across runs, requires network egress, and costs money/credits per compile.
* **`JITX`:** Commercial code-first EDA platform with strong schematic/placement generators and sub-circuit layout reuse, but relies on enterprise licenses and still hands off global routing to interactive ECAD or external autorouters.
* **`kbplacer` (KiCad Keyboard Ecosystem):** Does **not** autoroute full boards, *but* popularized **deterministic template track replication**—proving that simply copying a fixed relative switch-to-diode copper snippet across every key eliminates nearly half the manual clicks on a keyboard PCB.

### Summary Matrix (2026)

| Tool / Paradigm | Open Source? | Hermetic / Offline CLI? | Strict Determinism | Handles `51°` Splay Well? | 2-Layer Ground-Pour Friendly? |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Freerouting v2.x (`.dsn`/`.ses`)** | Yes (GPL) | Yes (needs JVM + custom `.dsn` I/O) | ~95% (`-mt 1 -is sequential`) | Yes | Mediocre (slices pours) |
| **`@tscircuit/capacity-autorouter`** | Yes (MIT) | Yes (Node/Bun JSON CLI) | **100%** | Weak (axis-aligned boxes) | Fair |
| **`OrthoRoute` (GPU PathFinder)** | Yes | No (needs CUDA + KiCad IPC) | Yes (if single-threaded) | Weak (90° Manhattan) | Poor (built for 6+ layers) |
| **Cloud AI (`Quilter` / `DeepPCB`)** | No | No (Cloud SaaS) | No (Stochastic RL) | Yes | Good |
| **Hybrid Domain-Specific Python Router** *(Below)* | **Yes (Yours)** | **Yes (Pure Python in Bazel)** | **100%** | **Native** | **Excellent** |

---

## 4. Anatomy of Routing Your Actual Boards (`flitter mk3s` / `mk3r`)

Let's count the actual nets and pads on **`flitter mk3r` (42 keys + RP2040 + USB-C)** to see what a router actually has to solve:

1. **42 Switch-to-Diode Nets (`switch-0/switch-to-diode` .. `switch-41/switch-to-diode`):**
   * **84 pads total.** Every single one connects `SW_i` Pad 2 `(-3.81, -2.54)` to `D_i` Pad 1 `(-5.0, -5.5)` in the switch's local coordinate frame! Zero variation across keys, splay angles, or stagger.
2. **Power, Ground & Local MCU/USB Support Nets (~18 local nets, ~55 pads):**
   * `USB-C` → two `5.1 kΩ` CC resistors + `TPD4E05U06` USON-10 pass-through ESD array.
   * `RP2040` → `12 MHz` crystal + `1 kΩ` damping resistor + two `15 pF` load caps; `W25Q128` QSPI flash (`6` short traces right below the QFN-56 bottom edge!) + `BOOTSEL` button; `27 Ω` USB `DP`/`DM` series resistors; `3.3V` LDO + decoupling capacitors; `GND` pads (which simply drop a short thermal/via stub to the front/back `ground` copper zone!).
   * **Crucial insight:** Every single component in `controller_rp2040` and `usbc_legacy` is placed by `kbtb/pcb.py` at **hardcoded relative offsets** from `controller_pose` and `connector_pose`! Their internal routing never changes!
3. **16 Matrix Nets (`4 rows + 12 cols`) + 1 USB Differential Pair (`usb_dp`, `usb_dn`):**
   * **Within each half's 3×6+3 key field:**
     * Each column net connects 3 vertically adjacent switches (`row 3 → row 2 → row 1`).
     * Each row net connects 6 horizontally adjacent diodes across the left hand and 6 across the right hand.
   * **Across the central MCU spine ("The Neck"):**
     * `16` matrix lines + `2` USB data lines + `1` `VBUS` trace need to travel from the inner column / top connector into `controller_pose` (`between(keys[17], keys[18])`).

> **Takeaway:** Out of ~230 pads on `flitter mk3r`, **~140 pads (60%+) belong to rigid local sub-circuits**, **~65 pads (28%) are regular row/column neighbor hops**, and **only ~19 traces** require actual obstacle-avoiding pathfinding into the MCU!

---

## 5. Concrete Architecture for 100% Deterministic Routing in `keyboard-toolbox`

When you decide to move beyond manual routing, here is the realistic 4-stage architecture ranked by engineering ROI—all 100% pure Python on top of your new `sexpdata` + `shapely` stack.

```mermaid
flowchart TD
  SPEC["Keyboard spec.json"] --> STAGE0["Stage 0: Angular Pin Assignment\n(Untangle MCU ratsnest in O(N^2))"]
  STAGE0 --> STAGE1["Stage 1: Rigid PcbSection Copper\n(SW->Diode, RP2040->QSPI/Xtal/Caps, USB-C->CC/ESD)"]
  STAGE1 --> STAGE2["Stage 2: Splay-Aware Matrix River Router\n(Cols on F.Cu, Rows on B.Cu, 0 vias)"]
  STAGE2 --> STAGE3{"Stage 3: 19-Trace MCU Neck"}
  STAGE3 -->|"Option A: Pure Python"| PF["Visibility-Graph PathFinder A*\n(+ Shapely clearance check)"]
  STAGE3 -->|"Option B: External CLI"| CAP["SimpleRouteJson -> capacity-autorouter\nor Seeded Freerouting .dsn/.ses"]
  PF --> ZONES["kicad-cli pcb drc --refill-zones"]
  CAP --> ZONES
```

### Stage 0: Co-Optimizing GPIO Pin Assignment (~120 LOC, Huge Win Even for Manual Routing!)
Right now, `flitter/mk3/layout.py` hardcodes:
```python
row_nets = (0, 5, 6, 7)
col_nets = list(reversed((1, 2, 3, 4, 8, 9, 10, 11, 12, 13, 14, 15)))
```
Even if you route **by hand**, picking the wrong GPIO permutation creates hideous ratsnest crossings around the QFN-56 / LQFP-48 package that force extra layer-jumping vias.
* Because `kbtb/qmk.py` generates `info.json` (`matrix_pins.rows` and `matrix_pins.cols`) automatically from `spec.json`, **the electrical pin assignment is a free variable**!
* **Algorithm:**
  1. Compute the world coordinates of every available GPIO pad on the placed MCU (`GP0..GP29` on RP2040) and sort them by polar angle $\theta \in [-\pi, \pi)$ around `controller_pose`.
  2. Compute the "anchor pad" of each row and column trunk closest to `controller_pose`, sorted by the same polar angle $\theta$.
  3. Match the cyclic sequence of `R + C` trunks to a monotonic subsequence of the `30` MCU GPIOs minimizing total Euclidean distance + angular twist (solvable deterministically in $<1\text{ ms}$ via dynamic programming).
* **Result:** A planar, zero-crossing fanout halo around the MCU.

### Stage 1: First-Class `PcbTrace` & `PcbVia` Inside `PcbSection` (~150 LOC)
Extend `kbtb/kicad.py` with two tiny NamedTuples—`PcbTrace(signal, layer, width, points)` and `PcbVia(signal, x, y, size=0.6, drill=0.3)`—that live inside `PcbSection` alongside `PcbComponent`:
* When `PcbSection` is placed at `PcbPosition(x, y, r, flip)`, transform every trace vertex with the exact same `pose.offset(px, py)` math and flip `F.Cu ↔ B.Cu` when `flip=True`, emitting KiCad `(segment (start ...) (end ...) (width ...) (layer ...) (net ...) (uuid ...))` and `(via ...)` nodes.
* Author the fixed copper inside `mx_switch_set()`, `usbc_legacy()`, and `controller_rp2040()` *once*:
  * All 42 `SW → Diode` traces are done forever.
  * The critical high-speed `RP2040 ↔ W25Q128` QSPI bus, `12 MHz` crystal guard loop, `27 Ω` USB differential pair launch, and `0.1 µF` decoupling vias are **hand-crafted once in Python** to datasheet layout standards instead of trusting an autorouter with crystal/QSPI parasitics!

### Stage 2: Any-Angle 2-Layer Matrix Trunk Router (~250 LOC)
Across each hand's key columns and rows, column stagger, hand splay (`51°`), and thumb arcs (`R=90 mm`) create non-orthogonal pad-to-pad angles everywhere—so forcing octilinear `0°/45°/90°` doglegs just adds unnecessary knees and extra copper:
* **Layer Discipline:** Route **Column chains strictly on `F.Cu`** (connecting THT switch Pad 1 → Pad 1 down each column) and **Row chains strictly on `B.Cu`** (connecting SMD `B.Cu` diode Pad 2 → Pad 2 across each row).
* **Direct Any-Angle / Tangent Routing:** Modern Gerber/LDI photoplotters have zero penalty for arbitrary-angle `G01` segments. Connect neighboring column switches and neighboring row diodes with **direct Euclidean segments** (`Pad → Pad`), inserting tangent waypoints only when a straight chord intersects a `Shapely` buffered keepout (`4.0 mm` central switch stem holes, `1.7 mm` guide pins, `2.4 mm` M2 mounting holes, or neighboring pads).
* **Obstacle Detouring:** When a straight segment hits a keepout disk/polygon, replace the chord with the shorter 2-segment bitangent path hugging the buffered clearance circle (`radius + clearance + width/2`)—essentially deterministic rubber-band routing without needing a full triangulation mesh.
* **Zero vias** across the entire key field, shorter traces, and maximum unbroken `B.Cu` + `F.Cu` ground pour area.

### Stage 3: Closing the Final 19-Trace MCU Neck
Once Stages 0–2 are in place, you only have ~19 non-crossing point-to-point connections left across the central MCU valley (plus connecting left-hand rows to right-hand rows across the bridge):

* **Path A — Pure-Python Any-Angle Visibility-Graph PathFinder (~500 LOC, Recommended):**
  1. Build a 2-layer **Euclidean tangent visibility graph** in the central region around buffered pad/hole polygons in `Shapely` (`F.Cu` and `B.Cu`), connected by candidate via nodes in open space. Dropping octilinear constraints means every graph edge is a true shortest-path tangent between obstacles.
  2. Route the `USB D+/D-` pair first along the shortest coupled corridor from `connector_pose` to the `27 Ω` termination resistors.
  3. Run deterministic **PathFinder negotiated-congestion A\*** over the 16 matrix fanout nets:
     $$\text{cost}(e) = \bigl(\text{base}(e) + h(e)\bigr) \cdot p(e)$$
     where $p(e)$ penalizes present sharing and $h(e)$ accumulates historical congestion across iterations, with a high via cost so nets stay on `F.Cu` or `B.Cu` unless forced to cross.
  4. Because Stage 0 already eliminated topological crossings, PathFinder typically converges in **1 to 3 passes (< 0.5 seconds in pure Python)**!
  5. Finish by running `kicad-cli pcb drc --refill-zones --save-board` (a flag native to KiCad 10's `kicad-cli pcb drc`!) so KiCad pours both `F.Cu` and `B.Cu` ground zones and verifies `0 violations, 0 unconnected items` in one headless step!

* **Path B — Bridge to `@tscircuit/capacity-autorouter` or Seeded Freerouting:**
  * If a future board has a dense, irregular multi-chip section (e.g., an onboard 4-port USB hub + RGB matrix driver + display FFC), emit pre-routed Stages 1–2 as locked obstacles and hand the remaining unrouted netlist to `capacity-autorouter` (`SimpleRouteJson`) or `freerouting.jar -mt 1 -is sequential`, then re-import the resulting segments into the `sexpdata` AST.

---

## 6. Bottom-Line Verdict for Your Stack

1. **Keeping manual routing right now was the pragmatic call:** General 2026 off-the-shelf autorouters either sacrifice Bazel hermeticity/determinism (cloud AI routers, live IPC plugins) or produce ugly copper on splayed 2-layer ergonomic boards (`OrthoRoute`, unconstrained Freerouting, axis-aligned `capacity-autorouter`).
2. ** KiCad 10 gave us the missing headless endgame piece:** Notice in `kicad-cli 10.0.8` (installed on your machine), `kicad-cli pcb drc --refill-zones --save-board --exit-code-violations` now **refills copper zones headlessly and validates 100% connectivity**—meaning the old KiCad 5 blocker (`pcbnew.ZONE_FILLER` unavailable standalone!) is completely gone.
3. **Best Upgrade Path When You Want Zero-Click PCBs:**
   * Don't adopt a monolithic black-box autorouter.
   * Implement **Stage 0 (Angular GPIO Pin Solver)** + **Stage 1 (`PcbSection` pre-routed switch-diode & MCU subcircuits)** first—that alone eliminates ~70% of manual KiCad work in ~270 lines of deterministic Python, improves hand-routing ergonomics immediately, and sets up Stage 2/3 to close the remaining matrix trunks and MCU neck cleanly.
