# Linux CPU contention and JNOX control deadlines

[CAP-017 / #497](https://github.com/Romanof123/JNOX/issues/497) · [Linux guest reference #501](https://github.com/Romanof123/JNOX/issues/501) · [Acceptance criteria](acceptance.md)

**150 of 150 JNOX EL0 control jobs met their 10 ms deadlines while Linux PID 1 continuously computed on the same virtual CPU.** A separate delayed job missed its deadline as expected. QEMU 6.2.0 used TCG, one Cortex-A72, GICv2 and 512 MiB. All times use the emulated 62.5 MHz physical counter. The figures apply to the five recorded boots and this bounded integer-only workload.

| Linux PID 1 | Jobs | Observed in spin loop | Largest start delay | Largest response | Misses |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Sleep](evidence/idle.uart) | 50 | 0 | 0.658560 ms | 0.712112 ms | 0 |
| [Spin 1](evidence/spin-1.uart) | 50 | 50 | 0.415360 ms | 0.459280 ms | 0 |
| [Spin 2](evidence/spin-2.uart) | 50 | 50 | 0.438464 ms | 0.480320 ms | 0 |
| [Spin 3](evidence/spin-3.uart) | 50 | 50 | 0.492336 ms | 0.533152 ms | 0 |
| [Spin with delayed control job 5](evidence/late.uart) | 5 | 5 | 0.408672 ms | 14.066368 ms | 1 |

## Execution and observation

The opt-in `control-bench` feature builds on the [EL2 and Linux guest sources from #505](https://github.com/Romanof123/JNOX/tree/8242428779fe9c9cebaea41c239b13e6cba2ab94/hypervisor). It uses a pinned, unmodified Alpine Linux Image and a dedicated initramfs. The Linux [PID 1 program](init.S) sends a startup marker and enters either nanosleep or an increment/branch loop. EL2 receives physical timer interrupt 26, saves the guest registers, switches from Linux VMID 1 to VMID 2, and dispatches a separate [JNOX EL0 assembly application](control.S). Its private stage-2 mapping contains the read-only program, the SVC vector and three translation tables. The job reads the counter, scans 256 samples and reports a generation-tagged alarm count through SVC and HVC. EL2 accepts the return only via the expected EL1 vector. The [JNOX periodic scheduler](../../kernel/src/task_policy_scheduler.rs) checks releases and completions. The Linux guest resumes between jobs. The monitor ends the run in EL2 and emits the buffered samples.

Each `CONTROL JOB` line contains hexadecimal job number, nominal release, timer service timestamp, interrupted Linux PC, saved PSTATE, guest X19, EL0 start, application result, EL2 receipt time and deadline-miss flag. Latencies begin at nominal release. The timer service sample includes interrupt entry and acknowledgement. All 150 busy samples were at Linux EL0 PC 0x410020 or 0x410024. The smallest increase between consecutive spin samples was 42,406,760 iterations. Independent UART decoding confirmed the timing results and all 205 application outputs. The late control spent 14.006448 ms between EL0 start and EL2 completion. The minimum observed margin across the three normal busy boots was 9.466848 ms.

This profile assumes a trusted, returning integer-only control program. It rearms the host timer upon return. Permanent application stalls, concurrent floating-point or TLS use, arbitrary guest failures, restart, DMA contention and hardware worst-case timing require additional testing. The Linux guest is continuously runnable during the busy interval. The counter and interrupted PCs provide evidence of work between preemptions, without assigning a host CPU-utilization percentage.

## Reproduce

Use the [pinned Linux fixture](https://github.com/Romanof123/JNOX/tree/96021d78d39abfe55170eca5ca4891d9213ee318/verification/linux-guest) to prepare the extracted Image matching [the input hashes](evidence/results.json). Use Linux or WSL with QEMU AArch64, dtc, Python 3, clang, lld, llvm-nm, llvm-objcopy and the Rust aarch64-unknown-none-softfloat target. From the repository root, pass a new output directory.

~~~sh
python3 -B verification/arm-guest-deadline/run.py /path/to/package/Image kernel/target/new-contention
python3 -B verification/arm-guest-deadline/run.py --replay verification/arm-guest-deadline/evidence
~~~

## 한국어

하나의 Arm 가상 CPU를 Linux와 JNOX 제어 앱이 공유했다. Linux가 CPU를 양보하지 않고 계산하는 세 번의 독립 부팅에서 물리 타이머가 반복문을 150회 선점했다. JNOX EL0 앱은 20ms 주기로 256개 샘플을 검사해 매번 올바른 결과를 제출했다. 예정 릴리스부터 완료를 받기까지 최대 0.533152ms가 걸렸다. 10ms 기한까지 최소 여유는 9.466848ms였다.

별도 대조 시험에서 다섯 번째 작업을 14ms 지연하자 스케줄러가 해당 작업의 위반 한 건을 기록했다. 이 수치는 단일 CPU QEMU 시험의 관측값이다. 제어 앱 장기 정지, 게스트 재시작, DMA 간섭 및 실보드의 최악 지연은 후속 항목이다.
