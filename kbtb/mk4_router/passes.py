"""A keyboard's routing passes (`Keyboard.routing`), with the default filled in."""

from __future__ import annotations

from kbtb.keyboard_pb2 import Keyboard
from kbtb.mk4_router.routing_pb2 import Routing

USB_NETS = ("usb_vbus", "usb_dp", "usb_dn")


def routing_passes(kb: Keyboard) -> list[Routing.Pass]:
    """`kb.routing.passes`; left unset, the USB nets joined between blocks, then the trunks."""
    if kb.HasField("routing"):
        return list(kb.routing.passes)
    return [
        Routing.Pass(connect=Routing.Connect(nets=USB_NETS)),
        Routing.Pass(trunks=Routing.Trunks()),
    ]
