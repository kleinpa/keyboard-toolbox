#!/bin/bash -ue

targets=(
    "//examples:unisplit42"
    "//examples:unisplit42_tar"
    "//examples:60ansi"
    "//examples:60ansi_tar"
    "//examples/routed:numpad17"
    "//examples/routed:numpad17_bom"
    "//examples/routed:numpad17_cpl"
)
files=(
    "examples/unisplit42.svg"
    "examples/unisplit42_tar.tar"
    "examples/60ansi.svg"
    "examples/60ansi_tar.tar"
    "examples/routed/numpad17.zip"
    "examples/routed/numpad17_bom.csv"
    "examples/routed/numpad17_cpl.csv"
)

bazelisk build "${targets[@]}" "$@"
ws=$(bazelisk info workspace)
bin=$(bazelisk info bazel-bin)
rm -rf "${ws}/dist"
for path in "${files[@]}"; do
    mkdir -p "$(dirname "${ws}/dist/${path}")"
    cp "${bin}/${path}" "${ws}/dist/${path}"
done
