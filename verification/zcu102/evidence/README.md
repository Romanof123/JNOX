# ZCU102 CPU0 task-policy results / ZCU102 CPU0 태스크 감시 결과

[#512](https://github.com/Romanof123/JNOX/issues/512) extends the native task contract in REQ-025, DES-014 and VER-025 to a second SoC family. The reviewed hardware map, implementation, repeatable guest commands and original observations are linked below. [Policy contract](../../../docs/native-task-policy.en-ko.md) · [Board source and licenses](../../../boards/zcu102/README.md) · [Guest commands](../README.md) · [Evidence archive](qemu-512.zip)

| Board / 보드 | Build / 빌드 | Emulator / 가상 시험 | Physical / 실물 |
| --- | --- | --- | --- |
| ZCU102 Rev 1.0 | Linux v6.12 DTB, Rust Cortex-A53 kernel, native C and Rust applications | Cadence UART0 TX, GICv2 physical timer INTID 30, priority preemption and per-task supervision | Not tested |

The board import retains 21 upstream files, including licenses and include dependencies. The independent rebuild matched all 21 against Linux commit `adc218676eef25575469234709c2d87185ca223a`. The DTB passed ten property checks and hashed to `a79142e6862d5ff6d70701b74bef7d78473e0052c6fe7c8d9f43060cb997c206`. dtc also reported upstream warnings about a duplicate remoteproc unit address and interrupt-provider address cells. The guest uses a fixed board map and direct ELF loading. It does not consume that DTB at boot.

QEMU 6.2.0 modeled four A53 CPUs with one TCG thread and 2 GiB RAM. CPU0 ran the workload. Secure and virtualization extensions were disabled. Development used implementation `e60ea65312cd`. A separate clean checkout of `6d80a70beee7` rebuilt the apps and kernel and ran each case on both the default clock and the instruction-count clock. All six captures in each set passed.

| Case | Observed result |
| --- | --- |
| 30 ms on | The non-completing C task `heavy.burn` faulted. Both sensor tasks and the Rust heartbeat finished. The guest also reported the explicit fault from `fault.report`. |
| Same five ELFs, watchdog off for `heavy.burn` | The same task exited with status 23. The guest recorded zero watchdog faults. |
| Second completion omitted | The C task `pair.omit` completed its first job. After its second start the guest recorded its watchdog fault at the logical boundary of the last completion plus 85 ms plus one counter tick. Its sibling continued in the same app and the separate Rust heartbeat completed subsequent jobs. |

In the independent instruction-clock monitored run, a PPI 30 release while `late.batch` was running had nominal counter value 6,946,569. The handler sampled 6,946,573. Rust `heartbeat.beat` started at 6,947,126 and issued its completion syscall at 6,947,254. In the omission run, the logical watchdog expiry and handler sample were 5,598,838 and 5,598,842. On the default clock they were 5,841,549 and 5,843,266. The counter rate was 62.5 MHz. The handler samples the counter after acknowledging the interrupt and disarming the timer. Physical interrupt latency and worst-case execution time remain unmeasured.

기본 시계와 명령어 기반 시계에서 각각 감시 켜짐·꺼짐·두 번째 완료 누락을 실행했다. 개발 6회와 별도 체크아웃의 독립 시험 6회를 통과했다. 85 ms 완료 누락은 해당 태스크만 중지시켰고 같은 C 앱의 다른 태스크와 Rust 앱은 이후에도 완료를 보고했다. 로그의 논리 만료 시각과 IRQ 처리기가 읽은 실제 가상 카운터 값은 별도 필드다. R5·DMA·SD·네트워크·TEE와 실보드 동작은 이 시험의 범위 밖이다.

## Regression and first failures / 회귀와 최초 실패

The original default-clock capture wrote each UART byte directly to a Windows-mounted file. It reached `DONE`, but the two healthy sensor tasks expired before their first dispatch. The accepted captures used Linux host memory for the live UART and copied the complete bytes after QEMU stopped. First-failure UART and the earlier instruction-clock control are included under `preliminary/`. The default-clock result remains a functional observation under the recorded host conditions.

Using QEMU `virt` and the instruction clock, the baseline and changed kernel produced identical six-task terminal counters. Their ELF hashes differ and are included. A preliminary virt command stopped before guest execution when QEMU tried to load an unused network ROM. Repeating with the existing network-disabled profile passed. On the stock QEMU 11.1.3 Pi 4 model, both ordinary fixed-priority applications exited 12 and 77 under FIFO and RR. FIFO showed zero timer rotations and RR showed 16. [Pi 4 baseline](../../../docs/evidence/pi4-native-fixed-applications-first.en-ko.md)

첫 시험에서 Windows 드라이브에 UART를 직접 기록했을 때 정상 태스크도 만료됐다. 이 실패 원본을 보존했다. 기존 virt의 여섯 태스크 결과와 Pi 4의 FIFO·RR 실행도 다시 확인했다. 실보드 시간 및 제품 안전 승인은 별도다.

## Inspect the independent capture / 독립 시험 재생

From the repository root on Linux or WSL, extract the archive into a new directory. The packet includes both teams' packaged kernel, policy, manifest, UART, emulator command and verdict for each accepted case. The hash list covers the archived inputs and observations.

The independent on/off policy binaries differ at one byte, the watchdog value. Build-directory differences changed the Rust ELF string table between the two teams' rebuilds, while the loadable Rust segments matched. Live capture records the kernel supplied to QEMU. Offline replay checks the paired inputs and UART against the scenarios; a UART stream alone does not uniquely identify an ELF.

```sh
work=$(mktemp -d)
unzip -q verification/zcu102/evidence/qemu-512.zip -d "$work/packet"
(cd "$work/packet" && sha256sum -c SHA256SUMS)
python3 verification/zcu102/run.py --case omission \
  --package "$work/packet/independent/packages/omission" \
  --uart "$work/packet/independent/instruction-omission/uart.bin" --out "$work/replay"
```
