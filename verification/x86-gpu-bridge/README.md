# x86 guest to physical GPU readback

## QEMU screen capture / 실제 게스트 화면

![QEMU VGA capture of the OpenGL lake scene](screen/frame.png)

The `gpu-screen` app completed all 39 requests below, then asked the Windows host to render a separate [OpenGL 4.6 scene](../../tools/gpu_bridge/lake.frag). The RTX 3070 returned RGB8 pixels over COM2. The ring-3 C process submitted each pixel to a bounded, sequential VGA gate. The Rust control process verified that its own access to the gate was denied. An extra write after the last pixel returned EINVAL.

QEMU's QMP `screendump` captured Standard VGA while the guest waited for acknowledgement. All **331,776 pixels** in the 768×432 PPM matched the physical GPU readback byte for byte. Decoding the published PNG yielded the same pixels. The runner holds the image until this comparison completes, then lets the guest finish. This single-frame bench covers presentation through the serial bridge. It measures neither interactive throughput nor safety-task latency. [Hashes](screen/result.json) · [Guest serial output](screen/guest.uart) · [Per-request results](screen/bridge.jsonl)

JNOX 사용자 앱이 호스트 RTX 3070에서 렌더링한 OpenGL 장면을 받아 QEMU VGA 화면에 표시했다. 게스트가 화면을 유지하는 동안 QMP로 캡처했고, 캡처 원본과 공개 PNG에서 각각 331,776개 픽셀이 모두 GPU 반환값과 일치했다. 위 풍경은 OpenGL 장면이며, 세 API의 버전별 실측은 아래 8×8 시험에 해당한다.

Tracks [#507](https://github.com/Romanof123/JNOX/issues/507). The `gpu-probe` profile boots two separate user ELF files in single-vCPU x86 QEMU TCG. The Rust process checks that the kernel denies it all three graphics test gates. The C process requests a version, profile and a different pair of RGB colors for each draw. It compares every byte of the returned 8×8 RGBA8 image in its own address space.

The kernel gates restrict the trusted test slot to bounded single-byte UART operations. A Windows renderer receives the fixed-format command over QEMU COM2, draws triangles on the physical NVIDIA GPU, reads the pixels, and sends them back. Guest verdicts travel over COM1. The host checks the requested colors independently and records the actual context or device version. The offscreen bridge has no dependency on a guest display server. The control path and per-byte polling are specific to this bench.

| Requested family | Version and profile coverage | Guest readbacks |
| --- | --- | ---: |
| Desktop OpenGL | 1.0–1.5, 2.0–2.1, 3.0–3.3, 4.0–4.6. Core and compatibility requests from 3.2 | 28/28 |
| OpenGL ES | 1.0, 1.1, 2.0, 3.0, 3.1, 3.2 | 6/6 |
| Vulkan | 1.0, 1.1, 1.2, 1.3, 1.4 | 5/5 |

All 39 requests produced matching pixels on a GeForce RTX 3070. WGL can return a newer compatible context. For example the reported ES contexts were 1.1 and 3.2. Vulkan set the requested core API version at instance creation and selected a physical device reporting 1.4.351. The draw uses a shared core graphics pipeline. Each record contains the actual version, renderer, raw response and a SHA-256 digest. [Host requests and responses](live/bridge.jsonl) · [Guest verdicts](live/guest.uart) · [Input hashes and outcome](live/result.json)

A second boot used identical kernel and user ELFs. The host flipped one bit in the first successful readback. The guest reported `MISMATCH`, returned status 15 and the bench exited with QEMU status 35. The successful run exited with status 33. Initial attempts to run QEMU directly across the Windows mount timed out before a draw. The reproduced runs stage the three ELFs and console log in a WSL Linux temporary directory. [Negative-control host record](reject/bridge.jsonl) · [Guest rejection](reject/guest.uart)

## Reproduce

Build in WSL from the repository root with the x86_64-unknown-none Rust target, GNU C compiler and binutils installed.

~~~sh
bash examples/x86-native/build.sh "$PWD/kernel/target/gpu-apps" gpu-probe
JNOX_PROFILE=fixed JNOX_APP=gpu-probe CARGO_TARGET_DIR="$PWD/kernel/target/gpu-probe" python3 tools/build_kernel.py --arch x86_64
objcopy -O elf32-i386 kernel/target/gpu-probe/x86_64-unknown-none/release/jnox-kernel-x86_64 kernel/target/gpu-probe.multiboot.elf
~~~

On Windows, install the Python Vulkan binding into the active environment. WGL uses the installed graphics driver. Pass the WSL path containing the matching QEMU `bin`, `lib` and `share/seabios` directories. Each run takes a new output directory.

~~~powershell
python -m pip install -r tools/gpu_bridge/vk_host_requirements.txt
$gpuArgs = @('--kernel','kernel/target/gpu-probe.multiboot.elf','--apps','kernel/target/gpu-apps','--qemu-root','/mnt/d/codex/jnox-x86-hosttools/local/usr')
python -B tools/gpu_bridge/verify_guest.py @gpuArgs --output kernel/target/new-gpu-matrix
python -B tools/gpu_bridge/verify_guest.py @gpuArgs --output kernel/target/new-gpu-corruption --corrupt
~~~

To reproduce the screen run, use the same kernel build command with the `gpu-probe` kernel profile and build its apps with `bash examples/x86-native/build.sh kernel/target/screen-apps gpu-screen` in WSL. The recorded run used `screen.multiboot.elf` for the same kernel profile. On Windows with Pillow installed, run the following from the repository root with a fresh output directory.

~~~powershell
python -B tools/gpu_bridge/verify_guest.py --kernel kernel/target/gpu-probe.multiboot.elf --apps kernel/target/screen-apps --qemu-root /mnt/d/codex/jnox-x86-hosttools/local/usr --screen --output kernel/target/new-screen
~~~

Use the generated `frame.ppm` for the original QMP capture and `frame.png` for the lossless published view. The evidence contains the SHA-256 of the decoded RGB pixels and the hash of the PNG file.

## Application API boundary and remaining work

This result covers guest-initiated hardware rendering through the fixed `DRAW` command. Native application-facing EGL/GL/GLES libraries, a Vulkan loader and ICD, general buffer and fence management, window-system presentation, version-specific feature tests, and conformance suites require additional work. Version requests and readback evidence establish coverage for this workload. Software compatibility, DMA isolation, denial-of-service bounds, coexistence with critical tasks, and real-board timing require their own evidence.

| Next requirement | Acceptance evidence |
| --- | --- |
| Load a standard graphics client | Boot a separately linked client with the JNOX userspace runtime. Record its loaded libraries, exported API and backend. [Native client preflight](../../tools/gpu_bridge/native_api/) |
| Submit general OpenGL / ES work | Run unmodified standard EGL and GL calls in the guest, create a requested profile, submit app-selected geometry and verify the readback. Track each supported version and extension against its specification. VirGL is a candidate transport. |
| Submit general Vulkan work | Run a Vulkan loader and compatible guest ICD. Exercise queue submission, memory ownership, synchronization, rendering and presentation, including features specific to each exposed version. Venus is a candidate transport. |
| Preserve the safety partition | With the graphics service busy or unresponsive, measure a supervised peer's deadlines and verify memory and device access restrictions, cancellation and recovery. |

The host and guest software requirements for VirGL and Venus depend on the selected transport. [QEMU virtio-gpu documentation](https://www.qemu.org/docs/master/system/devices/virtio/virtio-gpu.html) · [Mesa Venus requirements](https://docs.mesa3d.org/drivers/venus.html) · [OpenGL and ES specifications](https://registry.khronos.org/OpenGL/)

## 한국어

x86 JNOX 사용자 앱에서 그릴 색과 API 버전을 지정해 호스트의 실제 RTX 3070으로 보냈다. 게스트 앱이 39개 조합 모두에서 8×8 픽셀 전체를 확인했고, 픽셀 한 비트를 바꾼 시험에서는 오류를 검출했다. 이번 경로는 시험 전용 직렬 통신이다. 일반 앱이 표준 그래픽 라이브러리에 링크해 셰이더를 제출하고 창에 표시하는 기능, 버전별 기능 적합성, 안전 태스크와의 간섭은 후속 검증 항목이다.
