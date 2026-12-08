#!/usr/bin/env bash
# Run from Linux x86-64. No JNOX emulation or system installation is performed.
set -euo pipefail
src=$(cd "$(dirname "$0")" && pwd)
sysroot=$(realpath "${1:?provide an extracted Ubuntu Jammy amd64 graphics sysroot}")
out=$(realpath -m "${2:?provide a new output directory}")
control=$(realpath "${3:?provide a known-good JNOX x86 app ELF}")
mkdir "$out"
lib="$sysroot/usr/lib/x86_64-linux-gnu"
export LD_LIBRARY_PATH="$lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export LIBGL_DRIVERS_PATH="$lib/dri"
export EGL_PLATFORM=surfaceless
export __EGL_VENDOR_LIBRARY_FILENAMES="$sysroot/usr/share/glvnd/egl_vendor.d/50_mesa.json"
export LIBGL_ALWAYS_SOFTWARE=1
unset GALLIUM_DRIVER
# The distro ICD manifest names an absolute system path. Preserve its declared
# library and version, rebasing just the prefix inside the isolated sysroot.
python3 - "$sysroot" "$out" <<'PY'
import json
from pathlib import Path
import sys
root, out = map(Path, sys.argv[1:])
for driver in ('lvp', 'virtio'):
    manifest = json.loads((root / f'usr/share/vulkan/icd.d/{driver}_icd.x86_64.json').read_text())
    library = root / manifest['ICD']['library_path'].lstrip('/')
    assert library.is_file()
    manifest['ICD']['library_path'] = str(library)
    (out / f'{driver}.json').write_text(json.dumps(manifest))
PY
export VK_ICD_FILENAMES="$out/lvp.json"
export XDG_RUNTIME_DIR="$out/runtime"
mkdir -m 700 "$XDG_RUNTIME_DIR"
flags=(-std=c11 -O2 -Wall -Wextra -Werror -no-pie "-I$sysroot/usr/include" "-L$lib" "-Wl,-rpath-link,$lib")
cc "${flags[@]}" "$src/gl_client.c" -lEGL -lGL -o "$out/gl"
cc "${flags[@]}" -DPROBE_ES1 "$src/gl_client.c" -lEGL -lGLESv1_CM -o "$out/es1"
cc "${flags[@]}" -DPROBE_ES2 "$src/gl_client.c" -lEGL -lGLESv2 -o "$out/es2"
cc "${flags[@]}" "$src/vk_client.c" -lvulkan -o "$out/vk"
rustc --edition=2021 "$src/loader.rs" -o "$out/loader"
"$out/loader" "$control"
for app in gl es1 es2 vk; do
    sha256sum "$out/$app"
    if "$out/$app"; then
        echo "Linux client exit 0 ($app)"
    else
        rc=$?
        echo "Linux client exit $rc ($app)"
        [[ $app == es1 && $rc == 3 ]] || exit "$rc"
    fi
    readelf --wide --program-headers "$out/$app" | grep -E '^  (INTERP|DYNAMIC|LOAD)'
    readelf --wide --dynamic "$out/$app" | grep 'Shared library:'
    result=0
    "$out/loader" "$out/$app" || result=$?
    echo "Guest loader exit $result ($app)"
    if [[ $result != 0 && $result != 3 ]]; then exit "$result"; fi
done
for library in libEGL.so.1 libGL.so.1 libGLESv1_CM.so.1 libGLESv2.so.2 libvulkan.so.1; do
    sha256sum "$lib/$library"
    result=0
    "$out/loader" "$lib/$library" || result=$?
    echo "Guest loader exit $result ($library)"
    if [[ $result != 0 && $result != 3 ]]; then exit "$result"; fi
done

# The packaged vtest server and virpipe use this fixed Unix socket.
# Keep each connection local and never replace an existing server.
socket=/tmp/.virgl_test
if [[ -e $socket || -L $socket ]]; then
    echo "$socket is occupied" >&2
    exit 1
fi
umask 077
server="$sysroot/usr/bin/virgl_test_server"
"$server" --no-fork --use-egl-surfaceless > "$out/virgl.log" 2>&1 &
server_pid=$!
trap 'kill "$server_pid" 2>/dev/null || true; wait "$server_pid" 2>/dev/null || true' EXIT
for i in {1..100}; do
    [[ -S $socket ]] && break
    kill -0 "$server_pid"
    sleep .05
done
[[ -S $socket ]]
for app in gl es1 es2; do
    if response=$(GALLIUM_DRIVER=virpipe timeout 15 "$out/$app"); then
        echo "vtest $app | $response"
        [[ $response == *virgl* ]]
    else
        rc=$?
        echo "vtest exit $rc ($app)" >&2
        [[ $app == es1 && $rc == 3 ]] || exit "$rc"
    fi
done
rc=0
VN_DEBUG=vtest VK_ICD_FILENAMES="$out/virtio.json" timeout 15 "$out/vk" || rc=$?
echo "Venus-only ICD vtest client exit $rc"
[[ $rc == 0 || $rc == 1 || $rc == 2 ]]
