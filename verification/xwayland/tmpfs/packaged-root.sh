#!/bin/sh
# The caller holds the shared build/guest lock. Keep every attempt in a fresh OUT.
set -eu
runtime=$(realpath "${1:?Picolibc graphics runtime directory required}")
out=$(realpath -m "${2:?fresh output directory required}")
fixture=
if [ "$#" -gt 2 ]; then fixture=$(realpath "$3"); fi
mkdir "$out"
repo=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
cd "$repo"
export CARGO_BUILD_JOBS=1 CARGO_NET_OFFLINE=true CARGO_TARGET_DIR="$out/cargo"
export JNOX_NAMESPACE_ROM="$out/namespace.rom"
python3 - "$out" "$fixture" <<'PY'
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0, "tools")
from native_shell_rom import rom_image

out = Path(sys.argv[1])
sample = out / "sample.bin"
if sys.argv[2]:
    with Path(sys.argv[2]).open("rb") as source:
        data = source.read(1025)
else:
    data = bytes(range(143))
if not 65 <= len(data) <= 1024:
    raise SystemExit("the guest copy fixture needs 65..1024 bytes")
sample.write_bytes(data)
empty = out / "empty"
empty.touch(exist_ok=False)
entries, image = rom_image(["sample.bin=" + str(sample), "empty=" + str(empty)])
(out / "namespace.rom").write_bytes(image)
(out / "rom-manifest.json").write_text(json.dumps({
    "sha256": hashlib.sha256(image).hexdigest(), "files": entries}, indent=2) + "\n")
PY
sh sdk/native-aarch64/build-rust.sh --tmpfs verification/xwayland/tmpfs/rust-guest/Cargo.toml "$out/rust-reader.elf"
sh sdk/native-aarch64/build-rust.sh --features packaged-root services/socket/Cargo.toml "$out/broker.elf"
python3 examples/native-xwayland-shm/graphics_dup_gate.py "$runtime" "$out" "$(command -v qemu-system-aarch64)" \
    --tmpfs-packaged-root
