#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/../.."
repo=$PWD
out="$repo/kernel/target"
mkdir -p "$out/policy-inputs"
suite="${3:-missing}"
case "$suite" in
    missing) policies=(early late off); fixtures=x86-policy-response; extra=() ;;
    deadline) policies=(report silent strict18 strict35); fixtures=x86-deadline-actions; extra=(--deadline-actions) ;;
    *) echo "unknown policy suite: $suite" >&2; exit 2 ;;
esac
for p in "${policies[@]}"; do
    python3 -B tools/x86_super_policy.py "verification/$fixtures/policies/$p.txt" "$out/policy-inputs/$p.bin"
done
bash examples/x86-native/build.sh "$out/supervision-apps" supervision
JNOX_PROFILE=fixed JNOX_APP=supervision CARGO_TARGET_DIR="$out/policy-kernel" python3 tools/build_kernel.py --arch x86_64
echo "#[path = \"$repo/arch/x86_64/super_policy.rs\"] mod super_policy;" > "$out/policy-tests.rs"
rustc --edition 2021 --test "$out/policy-tests.rs" -o "$out/policy-decode-tests"
"$out/policy-decode-tests"
elf="$out/policy-kernel/x86_64-unknown-none/release/jnox-kernel-x86_64"
fw=()
if [[ -n "${JNOX_QEMU_FIRMWARE:-}" ]]; then fw=(--firmware-dir "$JNOX_QEMU_FIRMWARE"); fi
python3 -B tools/check_x86_policy_response.py run "$elf" "$out/supervision-apps/rust.elf" "$out/supervision-apps/c.elf" \
    "${extra[@]}" --policy-dir "$out/policy-inputs" "${fw[@]}" --output-dir "${1:?pass a new output directory}" --repeats "${2:-5}"
