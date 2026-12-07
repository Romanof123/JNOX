# Native application lifecycle / 네이티브 앱 적재와 재실행

The x86-64 PC test supplies two independent executables as Multiboot v1 modules alongside the kernel. In this boot profile the supervisor launches them serially, waits for each exit, reclaims its slot and repeats with a different argument. The same kernel can boot with replacement modules. The supervisor accepts the application's exit status. The host test checks the expected values for these two fixtures. [OS roadmap item 3](https://github.com/Romanof123/JNOX/issues/542) · [Application requirements, REQ-020 and REQ-022](https://github.com/Romanof123/JNOX/issues/12)

| Stage / 단계 | Implementation and acceptance / 구현 및 합격 기준 |
| --- | --- |
| Package / 패키징 | Rust and C compilers link independent static x86-64 executables. Each ELF has its own entry, RX code and RW data. [Build and link](../../examples/x86-native/build.sh) |
| Load / 적재 | Check ELF type, machine, segment bounds, permissions and file-backed entry before changing either page. Map one RX code page and a separate RW/NX data and stack page per slot. [ELF loader and negative tests](native_elf.rs) · [Address spaces](user_arch.rs) |
| Start / 시작 | Enter ring 3 with the ELF entry RIP, RDI = argc, RSI = argv and RSP mod 16 = 8. argv contains the app name, round string and a null pointer. The module checks both strings, the terminator, its initialized data and zero-initialized BSS. It then changes the data and eight BSS words. [Rust app](../../examples/x86-native/lifecycle.rs) · [C app](../../examples/x86-native/lifecycle.c) |
| Wait and reclaim / 종료와 회수 | Exit uses interrupt 0x32, RAX = 0x100 and RDI = application status. The saved CS identifies the calling privilege. The manager restores its stack and supervisor CR3, receives the status, unmaps and clears both user pages and clears the inactive kernel stack. The next generation reuses the slot and rebuilds its initial frame. [Launcher](native_apps.rs) |

첫 번째 실행에는 앱 이름과 문자열 `1`, 두 번째에는 같은 이름과 `2`를 전달했다. 두 앱은 이전 실행에서 바꾼 전역 변수와 BSS를 시작 시 다시 검사한다. 커널의 종료 처리와 관리자 복귀에서 각각 기록한 상태값이 일치했고, 두 회차에서 같은 슬롯의 물리 페이지를 재사용했다. [UART 원본](native-apps.qemu.txt) · [판정기](../../tools/x86_native_trace.py)

| App | User entry | CR3 / private data PA | First exit and wait | Second exit and wait |
| --- | --- | --- | --- | --- |
| Rust | 0x400011 | 0x11d000 / 0x122000 | 0x31 | 0x32 |
| C | 0x400000 | 0x123000 / 0x128000 | 0x41 | 0x42 |

## Reproduce / 재현

Use a Linux or WSL host with Rust target `x86_64-unknown-none`, a C compiler, GNU ld/objcopy, Python 3 and QEMU PC firmware. Run from the repository root. If firmware lives outside QEMU's search path, pass `--firmware-dir DIRECTORY` to the live checker.

```sh
out="$PWD/kernel/target"
bash examples/x86-native/build.sh "$out/native-apps"
JNOX_PROFILE=fixed JNOX_APP=native-apps CARGO_TARGET_DIR="$out/native-apps-release" \
    python3 tools/build_kernel.py --arch x86_64
kernel="$out/native-apps-release/x86_64-unknown-none/release/jnox-kernel-x86_64"
python3 tools/check_x86_boot.py "$kernel" --native-apps "$out/native-apps/rust.elf" "$out/native-apps/c.elf"
python3 tools/x86_native_trace.py arch/x86_64/native-apps.qemu.txt "$out/native-apps/rust.elf" "$out/native-apps/c.elf"
rustc --edition=2021 --test arch/x86_64/native_elf.rs -o "$out/native-elf-test"
"$out/native-elf-test"
python3 -B -m unittest discover -s tools -p 'test_x86*.py'
```

The recorded run used one `qemu64` TCG vCPU and 64 MiB on the PC machine. Both ELF entry addresses matched the saved load records. All four exits came from CS 0x23. The live check required the complete UART sequence and QEMU exit status 33. The boot, FIFO, RR, synchronous IPC, IPC fault, idle timeout, ring-3 IPC and ring-3 fault profiles also passed. Host checks covered 31 x86 trace tests, four build-runner tests and two Rust ELF loader tests.

An independent verifier booted the same kernel three times directly with GNU objcopy and QEMU. The normal capture matched all guest UART lines. Replacing the second module with the C source text produced two rejections, while both Rust runs completed. Supplying the Rust ELF in both positions made slot 1 receive the name `c`; that app exited with argument error `0xe1` twice. The manager collected both errors and released the slot. All three boots returned QEMU status 33. [Rejected module UART](native-reject.qemu.txt) · [Alternative exit UART](native-other-exit.qemu.txt)

독립 검증에서는 같은 커널에 다른 모듈을 넣어 재부팅했다. 손상된 형식은 적재 전에 거부했고, 유효한 앱이 인자 오류로 종료하면 관리자가 해당 오류값을 그대로 회수했다. 두 경우 모두 다른 앱의 재실행까지 완료했다.

```sh
objcopy -O elf32-i386 "$kernel" "$out/native-multiboot.elf"
for second in "$out/native-apps/c.elf" examples/x86-native/lifecycle.c "$out/native-apps/rust.elf"; do
    rc=0
    qemu-system-x86_64 -machine pc,accel=tcg -cpu qemu64 -smp 1 -m 64M -nodefaults \
        -display none -serial stdio -monitor none -no-reboot \
        -device isa-debug-exit,iobase=0xf4,iosize=0x04 -kernel "$out/native-multiboot.elf" \
        -initrd "$out/native-apps/rust.elf,$second" || rc=$?
    test "$rc" -eq 33 || exit 1
done
```

| Tested artifact | SHA-256 |
| --- | --- |
| Kernel | `8654757f1fafbf62ac03217d38de44cb3229b8c8af48e090773046d2dc912ad8` |
| Rust module | `676a06cc9aa3318e4d394aa9ca2b3470eddd316fd07680beab3b9277b841713d` |
| C module | `7c208bea0a719e00bf80790345fa6a89f5c73084a3e3d25bcfa933226100823b` |

The profile supports two ordered boot modules, two fixed reusable slots, one code page, up to 2048 bytes of application data/BSS and an integer-only startup/exit ABI. Interrupts stay masked while each user program runs. Mounting filesystems, invoking a shell, arbitrary dynamic ELF, preemption, full native SDK acceptance and prebuilt Linux CLI compatibility have separate acceptance criteria. Real-board timing and product safety qualification remain open.

이번 시험 범위는 단일 가상 CPU에서 부팅 모듈로 제공한 정적 앱의 순차 실행·종료·자원 재사용이다. 셸에서의 앱 적재, 태스크 감시, 기존 Linux 바이너리, 실보드 및 제품 기능안전 승인은 각각 후속 검증 대상으로 관리한다.
