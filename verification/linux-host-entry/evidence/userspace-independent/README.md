# Independent hosted Linux userspace result / Linux 게스트 사용자 공간 독립 검증

**Alpine Linux 6.18.65-0-virt reached BusyBox PID 1 at EL0 under JNOX EL2.** Two boots of the original #502 workload returned the correct answers to separate random challenges. Linux requested poweroff through PSCI on both boots. After each shutdown the observer resumed the machine, stopped it again and read PC `0x4008005c` in the JNOX EL2h park loop. [Measured values, inputs and capture hashes](receipt.json)

**JNOX EL2에서 Alpine Linux가 EL0의 BusyBox PID 1까지 부팅됐다.** #502 원본 작업을 두 번 실행해 서로 다른 128비트 챌린지에 대한 SHA-256 응답을 확인했다. 두 게스트 모두 Linux에서 PSCI 종료를 요청했다. 각각 종료 후 QEMU를 재개한 뒤 다시 멈춰 JNOX의 EL2h 대기 루프를 확인했다.

| Observation | Independent evidence |
| --- | --- |
| Host, guest and memory | The host's ERET targeted EL1h PC `0x40200000`. Physical memory contained the pinned full Image and initramfs and this boot's DTB. All live stage-2 leaves accounted for 128 guest RAM blocks of 2 MiB and two device pages. Guest IPAs `0x08010000` and `0x08011000` pointed to the GIC virtual CPU interface. PL011 and the physical GIC distributor had no guest passthrough mappings. Linux probed a PL011 at `0x09000000` and enabled `ttyAMA0`. |
| PID and challenge | The debugger followed the kernel's getpid syscall back into actual EL0 execution with X0=1. A 96-byte instruction sample matched a unique range of an executable PT_LOAD of the pinned static BusyBox ELF. The same Linux task made four stdout writev calls. Their successful user buffers reconstructed all four PID 1 records, including the digest independently calculated from the fresh challenge. The serial backend carried the same lines. Swapping the two boot challenges rejected both responses. |
| Interrupts | The debugger stepped the stock GICv2 IAR load, the Linux per-IRQ count store, the virtual-timer callback and the EOIR store. Two successive acknowledgements returned hardware INTID 27, Linux IRQ 11, with CNTV_CTL=5. The same kernel counter rose 0→1→2. Both EOIR writes contained 27. |
| Shutdown | The task identified by getpid issued AArch64 syscall 142 with Linux POWER_OFF. The stock PSCI poweroff path executed HVC #0 at EL1h with X0=`0x84000008`. At the EL2 vector, ESR was `0x5a000000` and the saved PC pointed immediately past the observed HVC. The debugger followed JNOX's host-return and halt symbols before it resumed the machine. |
| Rejected layout | A separate launch supplied the original Image and initramfs with the DTB's exclusive initrd end one byte too large. The first of the two watched host symbols was the EL2 halt, HCR_EL2=0, and UART recorded the DTB rejection. |

### Guest sleep / 게스트 유휴 복귀

A third boot used the same Image and initramfs. A shell invoked ordinary BusyBox sleep before replacing itself with the original `/init`. The debugger read a one-second timespec from the nanosleep syscall, observed WFI and its immediate successor, then PPI 27 as the first IAR read. The timer comparison value remained 507709314, Linux's IRQ count rose 784→785, and the syscall returned success at EL0. Guest procfs uptime advanced from 1.59 to 2.66 seconds. The original challenge and shutdown sequence then completed.

In this capture the timer was already expired at the WFI breakpoint. A separate retained run sampled an enabled, unexpired timer at WFI and an expired timer at IAR with the same comparison value, 500964483, and count 830→831. The captures establish guest idle progress and timer delivery during a requested sleep. Debugger pauses and additional ticks prevent attribution of the entire one-second interval to a single WFI. Host deadline assurance, SMP and physical-board behavior require separate measurements.

별도 부팅에서는 같은 커널·initramfs로 BusyBox의 1초 nanosleep을 실행하고 원본 `/init`으로 이어갔다. WFI 다음 명령까지의 진행, 첫 IAR의 INTID 27, Linux 카운터 784→785, EL0의 성공 반환을 확인했다. 게스트의 `/proc/uptime`은 1.59초에서 2.66초로 증가했다. 이 실행에서는 WFI 중단점에서 이미 타이머가 만료됐다. 앞선 별도 실행에서는 같은 비교값을 유지한 채 WFI의 미만료 상태가 IAR의 만료 상태로 바뀌었고 카운터는 830→831이었다. 계측 중단시간과 다른 타이머 틱이 있어 단일 WFI의 대기시간이나 호스트 실시간 마감 보장은 산정할 수 없다.

### Offline replay / 오프라인 재현

Use Linux/WSL, offline Rust target `aarch64-unknown-none-softfloat`, dtc, llvm-nm, QEMU AArch64 TCG, Python 3.8+ and the two original #502 APKs. Give the shell script a local Git repository containing the two measured trees, an existing lab directory with space for the build, and a fresh raw output path. It takes the lab's exclusive `run.lock` across the build and all four launches. The public commit IDs below select the same trees as the local IDs in the receipt. Local raw output includes each command line and DTB, debugger events, table dumps, operand snapshots, UART and final QMP register reads. Each replay uses new challenges. The transport helper's distributed copy has normalized line endings and trailing whitespace. The receipt identifies both byte representations.

```sh
evidence=verification/linux-host-entry/evidence/userspace-independent
bash "$evidence/run.sh" "$LOCAL_REPO" dbe7d44b65004b467c01e75e5183134bbfe5f19e \
  96021d78d39abfe55170eca5ca4891d9213ee318 "$ALPINE_APKS" "$LAB_DIR" "$NEW_RAW_DIR"
python3 "$evidence/compact.py" "$NEW_RAW_DIR" "$NEW_RAW_DIR/receipt.json"
```

로컬 저장소와 원본 APK 두 개를 준비한 뒤 위 명령을 실행한다. 매번 새 챌린지를 생성한다. 원본 UART·레지스터 관측값·메모리 덤프는 지정한 로컬 폴더에 보관한다. 공개용 JSON에는 관측값과 캡처 해시가 포함된다.
