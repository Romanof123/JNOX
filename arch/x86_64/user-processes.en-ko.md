# x86-64 user processes and IPC / 사용자 프로세스 격리 및 IPC

The `fixed/user-ipc` and `fixed/user-fault` QEMU PC images each start two separately mapped, built-in user programs on a single CPU. The client has base priority 8 and the server 7. Both start with hardware interrupts masked. Each can enter the kernel using software interrupt `0x32`. The existing FIFO scheduler and synchronous IPC implementation select the next process. The profile covers one user page fault. Arbitrary ELF loading, other exception classes, preemptive user workloads, SMP, hardware timing and product safety qualification require separate evidence.

두 프로세스가 같은 가상 주소에 서로 다른 값을 쓰고 IPC 전후에 자기 값을 읽는다. CPU가 저장한 CS·SS, 실제 CR3와 시스템 호출 프레임 위치를 커널에서 확인한다. 서버가 보호 페이지를 읽은 시험에서는 서버를 종료하고 호출자를 깨운 다음, 호출자의 메모리 갱신과 정상 종료까지 확인한다. 독립 실행 파일을 적재하는 단계는 [#12](https://github.com/Romanof123/JNOX/issues/12)에서 관리한다.

| Requirement / 요구사항 | Design and test / 설계·시험 | Evidence / 근거 |
| --- | --- | --- |
| REQ-001, REQ-008 | Per-process CR3, supervisor-only kernel mapping, private writable page, TSS kernel stack on user entry. | Both processes report CPL 3. Saved CS/SS are `0x23/0x1b`. Kernel verifies each syscall frame on the assigned kernel stack. [MMU and TSS](user_arch.rs) · [User entry and fault handling](user.rs) |
| REQ-011, REQ-024 | Only client 0 may call server 1. Requests and replies are copied in registers. | Server's reverse call returned `-13`. The allowed request `0x541` was received and answered with `0xfca`; both processes continued. [Normal UART](user-ipc.qemu.txt) |
| REQ-001, REQ-024 | Retire a process on a user page fault and complete its blocked caller with peer loss. | Server read supervisor VA `0x100000`. CPU reported error 5 (present page, user read), user RIP `0x40005e`. Caller returned with `-32`, updated its private value to `0xc101` and exited. [Fault UART](user-fault.qemu.txt) |

Each process has one read-only executable user code page at `0x400000` and one writable, non-executable data/stack page at `0x401000`. Its initial user RSP is `0x401ff8`. The first 2 MiB remain supervisor-only. On dispatch the kernel installs the destination CR3 and TSS.RSP0 before `iretq`. Only gate `0x32` allows software calls from CPL 3. Port I/O is restricted. The two process roots observed were `0x125000` and `0x12b000`. The data pages were backed by `0x12a000` and `0x130000`. The normal trace observed values `0xc101` and `0x5101` at the same user data address after IPC.

The IPC register ABI uses RAX for CALL (21), RECEIVE (22), REPLY (23) and status; RDI/RSI carry endpoint and word, or token and word. Two profile-specific operations record termination (`0x100`, RDI exit code) and emit a diagnostic checkpoint (`0x101`, RDI event, RSI observed value). The host replay checks checkpoint values against kernel observations, request and reply ordering, access denial, disjoint stacks and page identities, and the surviving process's progress. The live fault check also matches the CPU's saved RIP to the instruction offset in the server image. [User workload](user_tasks.S) · [Host replay](../../tools/x86_user_trace.py) · [Issue #541](https://github.com/Romanof123/JNOX/issues/541)

## Reproduce / 재현

From the repository root with the x86 QEMU prerequisites listed in the [port guide](README.md), run:

```sh
for app in user-ipc user-fault; do
    outdir="$PWD/kernel/target/x86-$app"
    JNOX_PROFILE=fixed JNOX_APP="$app" CARGO_TARGET_DIR="$outdir" \
        python3 tools/build_kernel.py --arch x86_64 || exit 1
    elf="$outdir/x86_64-unknown-none/release/jnox-kernel-x86_64"
    python3 tools/check_x86_boot.py "$elf" "--$app" || exit 1
done
python3 tools/x86_user_trace.py arch/x86_64/user-ipc.qemu.txt
python3 tools/x86_user_trace.py arch/x86_64/user-fault.qemu.txt --fault --kernel "$elf"
python3 -B -m unittest discover -s tools -p test_x86_user_trace.py
```

Both release images passed five consecutive boots on `pc,accel=tcg`, `qemu64`, one vCPU, 64 MiB. Each run produced the corresponding captured UART and QEMU exit 33. SHA-256 digests for the tested ELFs:

| Profile | ELF SHA-256 |
| --- | --- |
| user-ipc | `560b7295a9eac31bad0a406a6ad44b1ecbfde10a0dba2bb44954608c2d2f46fd` |
| user-fault | `ae3edf3efd5b09321288236d8208596e51bf237908078a6694ddc4d86cd3d34a` |

기존 x86 부팅, FIFO, RR, 정상 IPC, 실패 복구(#540), 유휴 상태에서의 복귀(#544)도 각각 QEMU에서 다시 확인했다. 위 결과는 고정 이미지에 포함한 사용자 프로그램 두 개와 해당 시험 조건에 적용한다.
