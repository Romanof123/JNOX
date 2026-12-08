# Native graphics ABI preflight / 네이티브 그래픽 ABI 사전 검증

Related requirement: [#507](https://github.com/Romanof123/JNOX/issues/507). This preflight compiles four x86-64 C applications against distribution Khronos headers and shared libraries. Each GL client creates an EGL pbuffer and context, sets and reads the viewport, and reports the actual API and renderer. The Vulkan client creates an instance, enumerates physical devices, and queries device properties. The script runs the same Linux executables through the production JNOX x86 ELF validator on the host. It also exercises the upstream Mesa VirGL transport over a local Unix socket. No QEMU instance is required.

## Observations

| Layer | Actual result in the reference run |
| --- | --- |
| Linux software reference | EGL 1.5, desktop GL 4.5 compatibility and ES 3.2 returned a matching viewport. The renderer was llvmpipe. The Vulkan 1.0 app enumerated a software physical device reporting Vulkan 1.3.255. |
| Linux client linked to GLES 1 | EGL context creation returned `EGL_BAD_ALLOC` on both local software and VirGL configurations. |
| Linux client through VirGL | Mesa's `virpipe` returned desktop GL 3.1 and ES 3.2 with `GL_RENDERER=virgl`. The separate vtest server used the software driver. |
| Linux Vulkan client through Venus | Mesa's virtio ICD reported `no venus capset` from the installed virglrenderer 0.9.1 test server. Instance creation returned `VK_ERROR_INCOMPATIBLE_DRIVER`. |
| JNOX x86 loader | The separately built JNOX Rust app was accepted. The four Linux client executables yielded `HeaderType`; the five shared libraries yielded `Header`. |

[Client output, ELF layout and SHA-256](reference.txt). The snapshot replaces the absolute checkout prefix with `<repo>`; the addresses, device strings, digests and verdicts are from the run. The primary Linux driver stack was Mesa 23.2.1, GLVND 1.4.0 and Vulkan loader 1.3.204.1 on Ubuntu Jammy amd64.

## Guest port boundary

The current [x86 loader](../../../arch/x86_64/native_elf.rs) accepts a freestanding static executable with one 4 KiB RX page and up to 2 KiB of initialized RW data and BSS. The Linux clients have multiple load segments, an ELF interpreter and dynamic dependencies. JNOX would need a native Mesa runtime port or an appropriate Linux userspace ABI before these clients could execute. A native port can statically link its dispatch library and provide JNOX allocation, mappings, threading, synchronization and a backend for command queues and fences. Independently, an actual accelerated virtual GPU path needs device discovery, resource lifetime management, authenticated service access and negotiated capsets; Venus also needs shared memory mapping and a compatible host renderer. A single context request exercises a subset of one driver on that configuration. Track individual extensions, profiles and required conformance tests as separate results. [Mesa VirGL](https://docs.mesa3d.org/drivers/virgl.html) · [Mesa Venus](https://docs.mesa3d.org/drivers/venus.html)

이 대조 시험은 표준 헤더로 빌드한 앱이 Linux에서 실제 Mesa를 호출하고, 현재 JNOX x86 앱 로더에서 어느 단계에 거부되는지 측정한다. VirGL Unix 소켓 시험과 Vulkan 소프트웨어 장치 열거는 Linux에서 실행했다. JNOX의 표준 앱 ABI와 실물 GPU 격리는 별도 검증 항목이다.

## Reproduce

Use x86-64 Ubuntu Jammy, a C compiler, binutils, Python 3 and Rust. Build the existing native JNOX workload once for a positive loader control. The following recipe only extracts packages in a scratch directory. Record package versions if the distribution repository has changed.

```bash
# From the JNOX root
bash examples/x86-native/build.sh kernel/target/supervision-apps supervision
repo=$PWD
stage="$repo/kernel/target/native-api-sysroot"
mkdir -p "$stage/root"
(
  cd "$stage"
  apt-get download libegl-dev libgl-dev libgles-dev libvulkan-dev libglvnd-dev \
    libegl1 libgl1 libgles1 libgles2 libvulkan1 libglvnd0 libglx0 \
    libegl-mesa0 libgbm1 libglapi-mesa libwayland-client0 libx11-xcb1 \
    libxcb-dri2-0 libxcb-dri3-0 libxcb-present0 libxcb-sync1 libxcb-xfixes0 \
    libxshmfence1 libgl1-mesa-dri libdrm-amdgpu1 libdrm-intel1 libdrm-nouveau2 \
    libdrm-radeon1 libsensors5 libllvm15 libpciaccess0 mesa-vulkan-drivers \
    libxcb-shm0 libvirglrenderer1 virgl-server libepoxy0
  for f in ./*.deb; do dpkg-deb -x "$f" root; done
)
bash tools/gpu_bridge/native_api/preflight.sh "$stage/root" \
  "$repo/kernel/target/new-native-api-results" "$repo/kernel/target/supervision-apps/rust.elf"
```

Supply a fresh results directory. The exit statuses printed for each app and each loader attempt are the individual outcomes. Exit zero from the script means the preflight reached the end with those observations. Software references do not measure hardware acceleration or a real-time deadline.
