# External per-task deadline actions

In the x86 supervision profile, the kernel loads two separately linked ring-3 ELF programs into separate address spaces. A third trusted boot module sets the timing and response for each task. The app reports completion of its own job through the existing syscall. The kernel reads the HPET and decides whether the deadline has expired before dispatching the syscall. Changing the text policy requires compiling and loading the policy at the next boot. Both user ELFs match the hashes from the preceding supervision experiment.

## Policy example

~~~text
version 1
app rust rust.elf
app c c.elf
task rust client _start 80 8 65 off
task c server _start 160 7 18 off
on-missing rust client isolate 70
on-missing c server off
on-deadline c server isolate
~~~

The C row gives its period in milliseconds, priority, relative completion deadline in milliseconds and continuous watchdog setting. The deadline includes its final microsecond. The kernel checks for expiry on timer and syscall entries. The three deadline actions are `off` (suppress the deadline event), `report` (record one miss and let the app continue), and `isolate` (record the miss and revoke the process and IPC endpoint). A separate `on-missing` cutoff can still isolate an unfinished job with deadline reporting disabled. When both actions request isolation the earlier deadline takes precedence. A policy without any `on-deadline` declaration retains its XSP1 encoding. In a mixed policy an omitted deadline action defaults to reporting when the missing-signal cutoff is enabled, otherwise off.

## Guest acceptance evidence

Each row used the same kernel and both ELFs on a uniprocessor x86 QEMU PC. The fault workload omitted the second C completion after a successful IPC reply. Times below are measured from that job's nominal release.

| C deadline action | Missing-signal action | Workload | Observed outcome in all three boots |
| --- | --- | --- | --- |
| Report at 18 ms | Off | Omit | One miss at 20.026–20.039 ms. Jobs 3 and 4 completed. |
| Off | Isolate at 45 ms | Omit | No deadline event. Missing-signal fault at 50.031–50.067 ms. |
| Isolate at 18 ms | Off | Normal | Four C completions, zero faults. |
| Isolate at 18 ms | Off | Omit | Deadline fault at 20.047–20.071 ms. |
| Isolate at 35 ms | Off | Omit | Deadline fault at 40.042–40.072 ms. |

The Rust peer completed all 120 jobs before its 65 ms deadlines. The maximum delay from the applicable cutoff to finished software isolation was 5.561 ms. The checker validates job IDs, time ordering, IPC payloads, process exit, absence of further victim events and the existing bench latency budgets. Existing XSP1 policies passed six further guest boots. [New traces and results](final/results.json) · [Input hashes](final/inputs.json) · [Regression results](legacy/results.json)

## Reproduction

~~~bash
python3 -B tools/x86_super_policy.py verification/x86-deadline-actions/policies/strict18.txt /tmp/strict18.bin
bash verification/x86-policy-response/run.sh kernel/target/new-deadline-results 3 deadline
bash verification/x86-policy-response/run.sh kernel/target/new-legacy-results 1 missing
python3 -B -m unittest discover -s tools -p 'test_x86*.py'
~~~

Use fresh output directories. On the recorded WSL host, add the extracted QEMU package's `usr/bin` to PATH, set `QEMU_MODULE_DIR` to its `usr/lib/x86_64-linux-gnu/qemu`, and set `JNOX_QEMU_FIRMWARE` to its `usr/share/seabios`. In the first launcher attempt the system accelerator module was incompatible. QEMU aborted before guest execution. All results in the table use the matching module.

## 한국어

앱 두 개와 커널은 각각 빌드한다. 앱은 자기 작업의 완료를 알리고, 커널이 부팅 때 읽은 정책을 기준으로 기한 초과를 기록하거나 해당 프로세스를 격리한다. 위 예시에서 C 앱의 주기는 160ms이고 완료 기한은 18ms다. 일반 앱은 `on-deadline`과 `on-missing`을 각각 끌 수 있다. 정책 파일을 다시 컴파일해 다음 부팅에 적용한다.

검증 범위는 프로세스당 태스크 1개, 단일 코어 x86 QEMU, 정상 완료와 완료 신호 누락이다. 실보드 지연 상한, 다중 태스크를 가진 한 프로세스의 부분 격리, 정책 서명과 실행 중 교체는 이 시험의 범위 밖이다.
