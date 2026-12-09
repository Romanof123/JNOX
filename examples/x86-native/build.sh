#!/usr/bin/env bash
set -eu

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
    echo "usage: bash examples/x86-native/build.sh OUTPUT_DIR [lifecycle|supervision|gpu-probe|gpu-screen]" >&2
    exit 2
fi
workload=${2:-lifecycle}
cflags=()
case "$workload" in
    lifecycle|supervision|gpu-probe) ;;
    gpu-screen) workload=gpu-probe; cflags=(-DJNOX_GPU_SCREEN) ;;
    *) echo "unknown x86 app workload: $workload" >&2; exit 2 ;;
esac
src=$(cd "$(dirname "$0")" && pwd)
out=$1
mkdir -p "$out"
stage=$(mktemp -d "$out/.x86-apps.XXXXXX")
trap 'rm -rf -- "$stage"' EXIT

rustc --edition 2021 --crate-type bin --emit=obj --target x86_64-unknown-none \
    -C panic=abort -C opt-level=s -C relocation-model=static \
    "$src/$workload.rs" -o "$stage/rust.o"
"${CC:-cc}" -m64 -Os -std=c11 -ffreestanding -fno-pic -fno-pie \
    -fno-stack-protector -fno-asynchronous-unwind-tables -mno-red-zone \
    -mgeneral-regs-only "${cflags[@]}" -c "$src/$workload.c" -o "$stage/c.o"
for app in rust c; do
    ld -m elf_x86_64 --build-id=none -z max-page-size=4096 \
        -T "$src/app.ld" -o "$stage/$app.elf" "$stage/$app.o"
done
mv "$stage/rust.elf" "$stage/c.elf" "$out/"
