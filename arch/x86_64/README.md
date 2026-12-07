# x86-64 QEMU PC kernel

The PC launcher can boot separately compiled Rust and C ELF modules, collect their exit codes and reuse their process slots. 별도로 빌드한 Rust·C 앱에 인자를 전달하고, 종료 후 같은 슬롯에서 다시 실행했다. [Native app lifecycle / 앱 적재와 재실행](native-apps.en-ko.md)

The fixed profiles now also run two isolated ring-3 processes on one virtual CPU. 사용자 모드 진입, 허가·거부된 IPC와 서버의 페이지 오류 이후 클라이언트 복귀를 검증했다. [User processes, IPC and fault containment / 사용자 프로세스 검증](user-processes.en-ko.md)

The Multiboot v1 loader enters a 32-bit assembly stub. The stub sets up bootstrap page tables, enters 64-bit long mode and calls the freestanding Rust kernel. The kernel configures COM1, the interrupt descriptor table, the 8259 PIC and the PIT. Three IRQ0 deliveries wake the CPU from HLT. After each interrupt the kernel passes the actual tick count to the existing JNOX FIFO and round-robin policy implementations and checks the selected task IDs. [Shared policy](../../kernel/src/fixed_policy.rs) · [Architecture requirement REQ-008](../../docs/requirements.en.md)

## Build and boot

Use Linux or WSL, Python 3, GNU objcopy, QEMU system x86 with PC firmware, and Rust 1.95.0. Run from the repository root with Cargo on PATH.

```sh
rustup target add --toolchain 1.95.0 x86_64-unknown-none
python3 tools/build_kernel.py --arch x86_64
python3 tools/check_x86_boot.py kernel/target/x86_64-unknown-none/release/jnox-kernel-x86_64
```

The launcher also accepts `JNOX_ARCH=x86_64` and `--kernel-profile speed`. The target defaults to board `pc`, profile `boot` and app `boot`. If `CARGO_TARGET_DIR` is set, use its path in the boot command. The verifier wraps the linked image in an ELF32 container for QEMU's Multiboot loader. The Rust payload runs as x86-64. A working run prints these UART lines in order and exits QEMU with status 33 through the optional ISA debug-exit device.

```text
JNOX x86_64 LONG MODE
IRQ0 FIFO=0 RR=1
IRQ0 FIFO=0 RR=0
IRQ0 FIFO=0 RR=1
JNOX x86_64 READY
```

## Verification scope / 검증 범위

The initial boot-profile release and speed kernels were observed on one QEMU 6.2 TCG vCPU (`pc`, `qemu64`, 64 MiB). Each boot checked the FIFO owner and RR rotation for two equal-priority ready IDs across three interrupts. A successful boot-profile check requires both the exact serial transcript and the QEMU exit status. The bootstrap maps the first 2 MiB for supervisor access.

An independent verifier launched the release ELF directly with GNU objcopy and QEMU on both `qemu64` and `max`, observed the same UART and exit status, and checked the IRQ0 handler against the ELF. The release ELF used for these checks had SHA-256 `cb34c7e72a4d5cceea4edaa3046b09918bb3c1e700740e8c03d160a4f4f63903`. The AArch64 default control also booted to `JNOX M1 READY`.

기본 부팅 시험에서는 PIT 인터럽트 세 번에 걸쳐 FIFO 선택이 0을 유지하고 RR 선택이 1→0→1로 바뀌는지 검사한다.

## Running FIFO and round-robin tasks / 태스크 실행 검증

The fixed profile starts two equal-priority Rust tasks on separate 16 KiB supervisor stacks. Each task spins with interrupts enabled, checks two register cookies after its timer wait, checks its stack-local value and exits. The 8254 PIT drives IRQ0. The interrupt gate saves the integer context, calls the shared policy and returns to the selected task with `iretq`. The quantum for this RR test is one delivered IRQ0. [Task code](schedule.rs) · [Context switch](switch.S) · [Trace checker](../../tools/check_x86_boot.py)

```sh
for policy in fifo rr; do
    outdir="$PWD/kernel/target/x86-$policy"
    JNOX_PROFILE=fixed JNOX_APP="fixed-$policy" CARGO_TARGET_DIR="$outdir" \
        python3 tools/build_kernel.py --arch x86_64 || exit 1
    python3 tools/check_x86_boot.py "$outdir/x86_64-unknown-none/release/jnox-kernel-x86_64" \
        --policy "$policy" || exit 1
done
python3 -B -m unittest discover -s tools -p test_x86_schedule_trace.py
```

| Release profile | Observed task execution on one QEMU PC vCPU | ELF SHA-256 |
| --- | --- | --- |
| [FIFO UART](fifo.qemu.txt) | IRQ0 retained task 0 twice. Its explicit yield selected task 1. Task 1 retained its turn across IRQ0 and exited. Task 0 resumed and exited. | `db046a85470bc8954e6c4c6775f113a07eef2b270e7a7324bee31cdf50d5c3de` |
| [RR UART](rr.qemu.txt) | Two IRQ0 deliveries switched 0 → 1 → 0. Task 0 exited, then task 1 resumed and exited. Neither task yielded. | `5c63490b721937607b298a701aaad7187c3ad583b7a51454c8cb3154d0a1e60f` |

On 2026-12-06 each release image passed five consecutive boots. Both tasks reported local addresses in their own linked stack regions. The host checker replays dispatch ownership and completion from UART and requires QEMU exit 33. These tests exercise integer kernel tasks on one virtual CPU. User-mode isolation, floating-point context, SMP, worst-case dispatch latency and physical hardware remain outside this evidence.

동일 우선순위의 커널 태스크 두 개를 각자 16 KiB 스택에서 실행했다. FIFO에서는 명시적으로 양보할 때까지 태스크 0이 실행됐고, RR에서는 타이머만으로 두 태스크가 선점되고 복귀했다. 릴리스 이미지별로 QEMU를 다섯 번 부팅해 태스크의 실행 순서와 종료를 확인했다. 실보드의 최악 지연 시간과 기능안전 승인은 별도 검증 대상이다.

[Physical PC verification / 실보드 검증 #536](https://github.com/Romanof123/JNOX/issues/536)

## Two-task synchronous IPC / 두 태스크 간 동기 IPC

The `fixed/ipc-sync` image runs a FIFO client (task 0) and server (task 1) on separate 16 KiB kernel stacks on one QEMU PC CPU. The compile-time route permits task 0 to call endpoint 1. A ring-0 `int 0x32` passes a 64-bit word. RAX selects CALL (21), RECEIVE (22) or REPLY (23). RDI and RSI carry the endpoint and request on call, or token and response on reply. On return RAX holds status. RECEIVE returns the token in RDI and request in RSI. CALL returns the reply in RDI. The server computes its response from the word it actually received. [Shared IPC implementation](../../kernel/src/sync_ipc.rs) · [x86 gate and tasks](ipc.rs) · [IPC-001 / REQ-024](../../docs/native-sync-ipc.en-ko.md)

| Observed order | Request received by task 1 | Reply received by task 0 |
| --- | --- | --- |
| Client called before the server entered receive | `0000000011223344` | `135799fb62002ce0` |
| Server blocked in receive before the next call | `aabbccdd00112233` | `6acc3bdd002ed9b7` |

Task 0 stayed blocked until each reply. Once ready, it resumed when task 1 blocked or exited. The trace checker checks both task entries, dispatch order, both sides' word values, both exits and QEMU status 33. The release image passed five boots on 2026-12-06. Its SHA-256 was `3dd282515ca061bd1cc32994400bd46d6b2f239c2b80b8b399812a87f0d1164c`. [UART capture](ipc.qemu.txt) · [Host trace tests](../../tools/test_x86_ipc_trace.py)

```sh
outdir="$PWD/kernel/target/x86-ipc"
JNOX_PROFILE=fixed JNOX_APP=ipc-sync CARGO_TARGET_DIR="$outdir" \
    python3 tools/build_kernel.py --arch x86_64
python3 tools/check_x86_boot.py "$outdir/x86_64-unknown-none/release/jnox-kernel-x86_64" --ipc
python3 -B -m unittest discover -s tools -p test_x86_ipc_trace.py
```

단일 가상 CPU에서 태스크 0이 보낸 두 요청을 태스크 1이 수신하고 계산한 값을 회신했다. 태스크 0은 회신까지 대기했고, 첫 회신 뒤에는 서버의 다음 수신 대기로, 두 번째 회신 뒤에는 서버 종료로 실행권을 되찾았다. 이 시험은 같은 커널 주소 공간에서 무기한 호출과 소프트웨어 인터럽트를 사용하며 하드웨어 IRQ는 마스킹한다. 사용자 모드 격리, IRQ 경합, IPC 타임아웃·최악 지연 시간 및 실보드 검증은 별도 범위다.

## Finite IPC calls and peer loss / IPC 기한과 서버 종료

The `fixed/ipc-faults` workload uses two ring-0 FIFO tasks on a single QEMU PC vCPU. Client 0 has base priority 8 and server 1 has 7. At the existing IPC gate, `CALL_UNTIL` (RAX = `0x115`) takes an absolute deadline in delivered PIT ticks in RDX; RDI selects the endpoint and RSI carries the request. The original CALL (21) still waits indefinitely. IRQ0 advances the shared IPC state and delivers completions before the scheduler selects its next task. A server can therefore withhold a reply without having to poll the IPC service for the caller to wake. [Port code](ipc.rs) · [Guest workload](ipc_faults.rs) · [REQ-024 / VER-024 and issue #540](https://github.com/Romanof123/JNOX/issues/540)

| Request and token | Deadline | Observed completion in the guest |
| --- | ---: | --- |
| Early reply, 1 | 16 | Tick 0: client returned with the computed word. |
| Withheld reply, 2 | 3 | Tick 3: IRQ0 switched from server to client with `-110` (timeout). Tick 4: the server's late reply returned `-116` (stale token) while the fresh request was pending. |
| Fresh request, 3 | 19 | Tick 4: client returned with `0x13579bdf2448cce0`. |
| Server exits holding request, 4 | 20 | Tick 4: server exit dispatched the client with `-32` (peer lost). |

Each transaction produced one wake and one caller return. The checked trace includes both stack addresses, request IDs, tokens, deadlines, IRQ ticks, results and dispatches. Five QEMU boots passed using the release ELF with SHA-256 `6955c6af217e7c6adc3e1a6a0652057bab83c3843119473506b34ea45b5db063`. The offline verifier checks the saved guest events; the live runner also requires QEMU exit status 33. [UART capture](ipc-faults.qemu.txt) · [Trace verifier](../../tools/x86_ipc_fault_trace.py)

```sh
outdir="$PWD/kernel/target/x86-ipc-faults"
JNOX_PROFILE=fixed JNOX_APP=ipc-faults CARGO_TARGET_DIR="$outdir" \
    python3 tools/build_kernel.py --arch x86_64
python3 tools/check_x86_boot.py "$outdir/x86_64-unknown-none/release/jnox-kernel-x86_64" --ipc-faults
python3 tools/x86_ipc_fault_trace.py arch/x86_64/ipc-faults.qemu.txt
python3 -B -m unittest discover -s tools -p test_x86_ipc_fault_trace.py
```

서버가 응답을 보류한 동안 실제 IRQ0가 호출자를 기한 틱 3에 깨웠다. 틱 4에서 이전 토큰을 거부했고, 같은 태스크 쌍이 새 요청을 완료했다. 서버가 마지막 요청을 보유한 채 종료하자 호출자가 한 번 복귀했다. 이 시험에서 서버는 실행권을 가진 상태로 인터럽트를 허용하고 HLT에서 대기한다. 모든 태스크가 IPC로 차단된 경우의 유휴 경로, 실보드 지연 상한, AArch64 안전 채널의 동시 틱 판정은 별도로 추적한다. [All tasks blocked / 유휴 처리 #544](https://github.com/Romanof123/JNOX/issues/544) · [Physical PC / 실보드 #538](https://github.com/Romanof123/JNOX/issues/538) · [Safety permit / 안전 채널 #401](https://github.com/Romanof123/JNOX/issues/401)

## Timeout while both tasks are blocked / 두 태스크가 모두 대기한 경우

In `fixed/ipc-idle`, the server receives a finite call and blocks in another receive while the client waits for its reply. With both endpoints blocked and no runnable task, the dispatcher starts an interruptible halt loop on a dedicated 16 KiB stack. IRQ0 advances the IPC clock and restores either the interrupted idle frame or the selected task. Once both tasks have exited, the kernel emits its completion marker. [Issue #544](https://github.com/Romanof123/JNOX/issues/544) · [Workload](ipc_idle.rs) · [Dispatcher](schedule.rs)

| Withheld request | IRQ ticks returning to idle | IRQ tick waking client 0 with `-110` | Subsequent reply |
| --- | --- | --- | --- |
| `0x201` | 1, 2 | 3 | `0x202` returned `0x13579bdf2428ece0` |
| `0x203` | 4, 5 | 6 | `0x204` returned `0x13579bdf24282ce0` |

Five release-image boots on one QEMU PC vCPU produced the same UART sequence and exit status 33. Each deadline woke the caller once. Both stack cookies survived, and the tasks exited in order. The live verifier compares the recorded idle stack pointer and post-HLT instruction pointer against symbols from the booted ELF. In this build all six IRQs reported RSP `0x123ff8` and RIP `0x101d2e`. Release ELF SHA-256: `72c7353eee1812227c8d4b704fa505000e44d506e48b4ce7b286bc34923c4338`. [UART](ipc-idle.qemu.txt) · [Independent replay](../../tools/x86_ipc_idle_trace.py)

```sh
outdir="$PWD/kernel/target/x86-ipc-idle"
JNOX_PROFILE=fixed JNOX_APP=ipc-idle CARGO_TARGET_DIR="$outdir" \
    python3 tools/build_kernel.py --arch x86_64
elf="$outdir/x86_64-unknown-none/release/jnox-kernel-x86_64"
python3 tools/check_x86_boot.py "$elf" --ipc-idle
python3 tools/x86_ipc_idle_trace.py arch/x86_64/ipc-idle.qemu.txt --kernel "$elf"
python3 -B -m unittest discover -s tools -p test_x86_ipc_idle_trace.py
```

서버가 두 번째 수신에서 차단되면 실행할 태스크가 없어 CPU가 전용 스택에서 대기한다. 실제 PIT IRQ가 틱 3과 6에 각각 호출자를 한 번 깨웠고, 이어진 두 새 요청이 서버를 깨워 정상 응답을 받았다. 두 태스크의 스택 값과 최종 종료 순서까지 확인했다. 검증 범위는 단일 가상 CPU의 커널 태스크이며 실보드 지연 시간은 [#538](https://github.com/Romanof123/JNOX/issues/538)에서 추적한다.
