# ZCU102 native task-policy guest verification

Run from the repository root in Linux or WSL. Install Python 3.10+, Clang, LLD, QEMU system AArch64, Cargo and the Rust targets `aarch64-unknown-none` (kernel) and `aarch64-unknown-none-softfloat` (application). Use a new directory for each capture.

~~~sh
work=$(mktemp -d)
python3 verification/zcu102/prepare.py "$work/packages"
for case in monitored unmonitored omission; do
    python3 verification/zcu102/run.py --case "$case" \
        --package "$work/packages/$case" --out "$work/run-$case" \
        --clock instruction --timeout 120 || exit 1
done
~~~

The first two packages reuse the five C/Rust ELFs built by `examples/native-task-policy/build.sh`. Only the watchdog field of `heavy.burn` changes. Preparation checks the native ELF hashes and writes `control-inputs.json`. Use `--apps EXISTING_DIRECTORY` on the prepare command to reuse those five ELFs and their generated policy files.

The replay recipe uses QEMU's instruction-count virtual clock (`-icount shift=0,align=off,sleep=off`). To exercise the default virtual clock, omit `--clock instruction` or specify `--clock default` and capture to a new directory. Synchronous UART output and host scheduling can affect deadline and watchdog outcomes in that mode. QEMU writes the UART to a temporary file in Linux `/dev/shm` when available, falling back to the host temporary directory. After QEMU stops, the runner copies the original bytes to `uart.bin`, including partial traces on failure. Each live capture records the clock, serial path and emulator options in `launch.json`.

| Case | Required guest observations |
| --- | --- |
| Monitored | Both C sensor tasks finish with their expected counts and exit statuses. The C batch task misses its deadline and exits 24. The self-reporting task faults with 37. User-mode PPI30 stops the running C burn task at the configured watchdog tick. The Rust heartbeat completes subsequent jobs and exits 25. |
| Unmonitored | The same six task identities execute. The C burn task exits 23 and the trace contains zero watchdog events. The delayed batch and healthy peers still finish. |
| Omission | One C task completes its first job. During its second release, it calculates without another completion. PPI30 stops that task at the tick following its last completion plus 85 ms. A sibling in the same C address space and a Rust peer both complete later jobs and exit normally. |

For every case the replay compares the kernel and JNP1 package hashes, checks the embedded ELF images and function entries, and reconciles all task event counts against the UART summaries. It requires a higher-priority release interrupting a lower-priority user task on PPI30, followed by the higher-priority task's START and its completion or exit system call. Each run preserves `launch.json`, the original `uart.bin`, both QEMU output streams and `result.json`, including failed boots. The default wall-clock deadline is 30 seconds. The ZCU102 machine models four A53 CPUs and CPU0 receives the ELF entry from QEMU's generic loader.

Replay an existing UART against the corresponding package with a fresh result directory.

~~~sh
python3 verification/zcu102/run.py --case omission --package "$work/packages/omission" \
    --uart "$work/run-omission/uart.bin" --out "$work/replay-omission"
~~~

The saved counter values describe the QEMU run. Physical board boot, device timing bounds and hardware isolation require separate evidence.

Linux 또는 WSL에서 위 명령을 실행하면 감시 활성·비활성 대조군과 두 번째 작업의 완료 누락 구성을 각각 부팅한다. 검증기는 동일 C 앱의 다른 태스크와 Rust 태스크가 고장 후에도 계속 실행되는지 확인한다. UART의 IRQ 30, 우선순위가 높은 태스크의 실행 시작과 후속 시스템 호출도 대조한다. 실제 보드 검증이나 최악 실행시간 판정에는 별도 측정이 필요하다.
