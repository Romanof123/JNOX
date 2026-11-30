#!/usr/bin/env bash
set -euo pipefail
umask 077
if [[ $# != 6 ]]; then
  echo 'Usage: bash run.sh REPO HOST_COMMIT FIXTURE_COMMIT INTAKE LAB_DIR NEW_RAW_DIR' >&2
  exit 2
fi
repo=$(realpath "$1")
host_rev=$2
fixture_rev=$3
intake=$(realpath "$4")
lab=$(realpath "$5")
out=$(realpath -m "$6")
script=$(cd "$(dirname "$0")" && pwd)
[[ $host_rev =~ ^[0-9a-f]{40}$ && $fixture_rev =~ ^[0-9a-f]{40}$ ]]
export CARGO_NET_OFFLINE=true CARGO_BUILD_JOBS=1 PYTHONDONTWRITEBYTECODE=1
export PATH="$HOME/.cargo/bin:$PATH"
exec 9>>"$lab/run.lock"
flock -x 9
mkdir "$out"
trial=$(mktemp -d "$lab/userspace501-independent.XXXXXXXX")
mkdir "$trial/src" "$trial/fixture"
printf '%s\n' "$trial" > "$out/build-dir.txt"
gitx() { git -c safe.directory="$repo" -C "$repo" "$@"; }
test "$(gitx rev-parse "$host_rev^{tree}")" = 397345369c617aa325b105a5fad6f5fa1973e76e
test "$(gitx rev-parse "$fixture_rev^{tree}")" = 3bb7dc5c68801938e534e00953e2db6c22977b7f
gitx archive "$host_rev" hypervisor verification/linux-host-entry/guest.dts.in | tar -xf - -C "$trial/src"
gitx archive "$fixture_rev" verification/linux-guest | tar -xf - -C "$trial/fixture"
printf '%s\n' "$host_rev" "$fixture_rev" > "$out/revisions.txt"
cd "$trial/src"
export CARGO_TARGET_DIR="$trial/target"
target=aarch64-unknown-none-softfloat
cargo build --offline --locked --release --target "$target" --features linux-guest \
  --manifest-path hypervisor/Cargo.toml -j1 > "$out/build.log" 2>&1
rustc -Vv > "$out/rustc.txt"
python3 -B "$trial/fixture/verification/linux-guest/baseline.py" prepare --intake "$intake" --out "$trial/package"
timeout --kill-after=8s 300s python3 -B "$script/witness.py" \
  --host "$trial/target/$target/release/jnox-hypervisor" --package "$trial/package" \
  --apk "$intake/linux-virt-6.18.65-r0.apk" --dts "$trial/src/verification/linux-host-entry/guest.dts.in" \
  --out "$out/boots" 2>&1 | tee "$out/witness.log"
