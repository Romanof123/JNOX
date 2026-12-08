#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
out="$PWD/kernel/target"
fw=()
if [[ -n "${JNOX_QEMU_FIRMWARE:-}" ]]; then fw=(--firmware-dir "$JNOX_QEMU_FIRMWARE"); fi
mkdir -p "$out/regression-logs"
bash examples/x86-native/build.sh "$out/supervision-apps" supervision
bash examples/x86-native/build.sh "$out/native-apps"
rustc --edition=2021 --test arch/x86_64/native_elf.rs -o "$out/native-elf-test"
"$out/native-elf-test"
rustc --edition=2021 --test kernel/src/task_policy_scheduler.rs -o "$out/policy-test"
"$out/policy-test"
python3 -B -m unittest discover -s tools -p 'test_x86*.py'
python3 -B -m unittest discover -s tools -p 'test_build_kernel.py'
for app in boot fixed-fifo fixed-rr ipc-sync ipc-faults ipc-idle user-ipc user-fault native-apps; do
    profile=fixed
    case "$app" in
        boot) profile=boot; set -- ;;
        fixed-*) set -- --policy "${app#fixed-}" ;;
        ipc-sync) set -- --ipc ;;
        native-apps) set -- --native-apps "$out/native-apps/rust.elf" "$out/native-apps/c.elf" ;;
        *) set -- "--$app" ;;
    esac
    dest="$out/regression-$app"
    JNOX_PROFILE="$profile" JNOX_APP="$app" CARGO_TARGET_DIR="$dest" python3 tools/build_kernel.py --arch x86_64
    elf="$dest/x86_64-unknown-none/release/jnox-kernel-x86_64"
    python3 -B tools/check_x86_boot.py "$elf" "${fw[@]}" "$@" > "$out/regression-logs/$app.uart"
    echo "$app $(tail -1 "$out/regression-logs/$app.uart")"
done
