# Per-task completion policy and fault isolation / 앱별 감시와 고장 격리

Base revision `05bfea0` supplied two separately built user processes, synchronous IPC, a periodic PIT wakeup and an independent HPET clock. This local follow-up loads an optional third Multiboot module. A host compiler reuses the existing v1 app/task parser and adds an explicit per-task missing-completion action. The guest validates the complete fixed-size policy before launching either ELF. With two modules the earlier completion-supervision profile still runs.

The configured period and deadline are used by each process's periodic scheduler. A separate cutoff is relative to its nominal release. Both times are inclusive. An enabled task that remains incomplete after the cutoff loses its runnable context, IPC endpoint and user mappings. Its user code and data are cleared. The kernel samples HPET again after cleanup. A caller waiting on that endpoint wakes with EPIPE; a subsequent call to it also returns EPIPE. The timing monitor and the isolation decision do not branch on which fault the app was asked to exhibit.

## Configuration / 정책 설정

Rust runs every 80 ms with a 65 ms completion deadline and 70 ms missing-signal cutoff. C runs every 160 ms with an 18 ms completion deadline. All three external policies share the same app declarations and task rows; only the C missing-signal rule changes. In the off case C can relinquish an incomplete job and run at the next scheduled release. No completion signal is synthesized.

```text
app c c.elf
task c server _start 160 7 18 off
on-missing c server isolate 25
```

The last `off` on the task row refers to the existing continuous watchdog, which this x86 profile does not provide. The independent `on-missing` row selects completion monitoring. Use `isolate 45` for the later cutoff or `on-missing c server off` for an unmonitored task. These changes require compiling the text file only. [Early](policies/early.txt) · [Late](policies/late.txt) · [Off](policies/off.txt) · [Compiler](../../tools/x86_super_policy.py) · [Guest decoder](../../arch/x86_64/super_policy.rs)

## Measured result / 실측 결과

Five cold boots of each case ran on QEMU 6.2.0 TCG, one qemu64 CPU, 64 MiB. Boot arguments select app behavior. Hashes for the kernel, Multiboot wrapper, Rust ELF and C ELF are identical across all 30 boots. Their only policy input is the separately supplied module. Each UART was captured in full with a recorded QEMU exit status of 33. An independent reviewer decoded the raw UART events, timing and hashes.

| C policy and workload | Actual outcome in five boots | Healthy Rust jobs completed before deadline |
| --- | --- | ---: |
| 25 ms, normal | Both apps finish every job, 0 faults | 40/40 |
| 25 ms, one missing signal | C job 2 isolated, 30.046–30.171 ms after nominal release | 40/40 |
| 45 ms, same missing signal | C job 2 isolated; fault detected 50.023–50.061 ms after nominal release | 40/40 |
| Off, same missing signal | C completed 15 of 20 jobs, ran all subsequent jobs and exited; 0 faults | 40/40 |
| 25 ms, server spins after receive | IRQ observed C on CPU, Rust blocked in its call; isolation returned EPIPE to Rust | 40/40 |
| 25 ms, server blocks after receive | IRQ observed idle CPU with both tasks blocked; isolation returned EPIPE to Rust | 40/40 |

For the two omission rows, times in the table refer to fault detection. Across the 20 isolations, the largest cutoff-to-detection delay was **5.171 ms** (bench limit 12 ms); cutoff-to-isolation was **5.666 ms** (limit 15 ms). The largest observed interval from detection to isolation was **0.596 ms**. The ten callers already blocked at the instant of isolation observed EPIPE within **5.708 ms** of the cutoff. All 100 healthy jobs released after isolation met their deadlines. These are finite measurements of the approved bench scope. The profile still uses a periodic PIT and its sampling interval is visible in the detection delays. [Budgets and rationale](acceptance.md) · [All per-job timings](jobs.csv) · [Final metrics and failures](final/results.json) · [Input hashes](final/inputs.json)

고장 검출 시각과 격리 완료 시각은 각각 측정했다. CPU를 점유한 경우에는 타이머 인터럽트가 실제 서버의 사용자 프레임을 선점했고, 양쪽이 IPC를 기다리는 경우에는 유휴 CPU의 인터럽트에서 판정했다. 두 경우 모두 Rust 호출자가 깨어나 오류를 확인한 뒤 나머지 작업을 완료했다. 시간 예산의 종료점은 소프트웨어 격리 완료다. 물리 안전 출력, 액추에이터 반응, FTTI 승인 및 실보드 최악 지연은 별도 검증 대상이다.

[CPU spin UART](final/01-early-spin.uart) · [IPC block UART](final/01-early-block.uart) · [Unmonitored omission UART](final/01-off-omit.uart)

## Reproduction and controls / 재현과 회귀

```bash
# From the repository root. Point JNOX_QEMU_FIRMWARE to SeaBIOS if needed.
bash verification/x86-policy-response/run.sh kernel/target/new-policy-results 5
python3 -B tools/check_x86_policy_response.py replay verification/x86-policy-response/final/01-early-spin.uart --policy early --mode spin
bash verification/x86-app-supervision/regress.sh
```

The first development trial rejected four UARTs because the checker expected ESRCH on a subsequent call to a dead endpoint. The existing IPC contract returns EPIPE both when closing an outstanding call and on a fresh call to that dead server. The corrected oracle checks the blocked-state snapshots and the event order to distinguish these paths and rejects an incorrect errno. Original trial records are retained under [trial-01](trial-01/results.json). Only [final](final/results.json) contributes to the 30-boot table. A subsequent one-repeat run of the reproduction script passed all six cases with byte-identical inputs.

Regression checks passed for the nine pre-existing x86 QEMU profiles and four legacy two-module supervision boots (normal and omission twice each). Host checks covered 42 x86 Python tests, four build-runner tests, two ELF tests, five periodic scheduler tests and two Rust policy-decoder tests. This policy profile has one task per fixed Rust/C slot and assumes a trusted boot-module order. It does not measure authenticated deployment, real actuator timing, continuous watchdog coverage, TEE interference or SMP scheduling. [Legacy supervision boots](legacy/results.json) · [Earlier x86 regression logs](regressions)
