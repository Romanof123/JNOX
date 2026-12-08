# x86-64 periodic IPC and completion supervision / 앱별 기한 감시

Local QEMU verification for roadmap #542 item 4, based on main `72fc6d6245a36b3e1a63f3349bc2b05064c964b1`. Five alternating pairs of cold boots used identical kernel, Multiboot wrapper, Rust ELF and C ELF. Only the boot argument changed. The kernel passes the selected argument to the apps; the C app omits one completion syscall in its second job after replying. The deadline monitor uses the same policy and code in both boots.

| App / 앱 | Period | Relative deadline | Jobs per boot | Normal, completed / released | Omission, completed / released |
| --- | ---: | ---: | ---: | ---: | ---: |
| Rust client, PID 0 | 40 ms | 30 ms | 8 | 40/40 | 40/40 |
| C server, PID 1 | 80 ms | 55 ms | 4 | 20/20 | 15/20 |

PIT IRQ0 supplied periodic wakeups (about 10 ms). HPET supplied elapsed guest microseconds independently of delivered PIT ticks. Each task has its own ring-3 frame, page tables and periodic monitor. The dispatcher derives identity from the running process, validates CR3/CPL3 and uses the common synchronous IPC and periodic deadline implementations. Both apps check the words they receive. Each odd client job sends a request and waits for the reply computed by the server. There were 40 independently decoded round trips. The kernel buffers observations and prints them after both applications exit. [Monitor and dispatcher](../../arch/x86_64/supervision.rs) · [Clock](../../arch/x86_64/super_clock.rs) · [Rust client](../../examples/x86-native/supervision.rs) · [C server](../../examples/x86-native/supervision.c)

The common nominal release epoch is set after boot. RELEASE is the time the kernel observed and processed the release. START is the first userspace reporting syscall after wakeup. COMPLETE is the kernel observation of the app's completion signal. Deadlines are inclusive and relative to the nominal release. MISS_IRQ is a real deadline-miss event delivered by the monitor on an IRQ. After a miss the fixture allows the task that already requested its next job to resume on the next nominal phase. The fixture uses a fixed two-app configuration and does not exercise a product fault reaction or the separate watchdog timeout.

## Final measurements / 최종 실측

All ten QEMU processes exited with status 33. Across all 120 releases the largest observed release lateness was 77 µs. The maximal observed start lateness was 520 µs for Rust and 870 µs for C. In every injected boot only C job 2 missed. Its detection delays after the configured absolute deadline were 5029, 5053, 5058, 5061 and 5051 µs. The original deadline was retained.

검출 이후 Rust 앱은 각 부팅의 5~8회차, 합계 20회를 모두 기한 안에 완료했다. 이 회차끼리 비교한 시작 간격은 39.964~40.034 ms, 최소 완료 여유는 29.838 ms였다. 첫 누락 부팅에서 C 2회차의 실제 릴리스와 기한은 110180 µs와 165154 µs였고, 완료 신호가 없어 170183 µs에 위반이 기록됐다. 이어 Rust 5회차는 190182 µs에 릴리스돼 190263 µs에 완료됐고 기한은 220154 µs였다. 원래 주기에 대한 지연과 실제 시작 간격은 서로 다른 지표다.

[All 120 jobs as CSV](jobs.csv) · [Normal UART](final/01-normal.uart) · [Omission UART](final/01-omit.uart) · [All runs and margins](final/results.json) · [Image digests and machine](final/inputs.json) · [Existing regression UARTs](regressions)

Independent review decoded the ten final UARTs separately from the runner and verified process ownership, IPC ordering, all missing/completed jobs, post-fault timing and UART hashes. These are finite single-vCPU QEMU TCG measurements. They do not bound physical latency. The initial local development suite in `run-01/` used an earlier kernel digest; all figures above use `final/`.

## Reproduction / 재현

Run from the repository root with a Linux host or WSL x86-64 Rust/C toolchain, GNU objcopy and QEMU. Set `JNOX_QEMU_FIRMWARE` to the SeaBIOS directory if needed. Use a new output directory on each run to preserve existing evidence.

```bash
bash verification/x86-app-supervision/regress.sh
out="$PWD/kernel/target"
JNOX_APP=supervision JNOX_PROFILE=fixed CARGO_TARGET_DIR="$out/supervision" \
    python3 tools/build_kernel.py --arch x86_64
elf="$out/supervision/x86_64-unknown-none/release/jnox-kernel-x86_64"
fw=()
if [[ -n "${JNOX_QEMU_FIRMWARE:-}" ]]; then fw=(--firmware-dir "$JNOX_QEMU_FIRMWARE"); fi
python3 -B tools/check_x86_supervision.py run "$elf" "$out/supervision-apps/rust.elf" \
    "$out/supervision-apps/c.elf" "${fw[@]}" --output-dir "$out/replay-new" --repeats 5
python3 -B tools/check_x86_supervision.py replay verification/x86-app-supervision/final/01-omit.uart --mode omit
```

The regression script also ran the nine existing x86 QEMU profiles (boot, FIFO, RR, IPC, IPC failure, idle timeout, ring-3 IPC, user fault, native ELF lifecycle), 35 x86 Python tests, four build-runner tests, two ELF loader tests and five shared periodic scheduler tests. Each existing QEMU checker observed its expected serial sequence and exit status 33.
