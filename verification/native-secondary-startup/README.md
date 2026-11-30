# Native secondary startup on QEMU virt

The optional `--secondary-startup` package flag starts CPU1 through PSCI CPU_ON over HVC before CPU0 installs EL0 page tables or initializes application services. This profile takes three ordinary FIFO or RR native processes with a directed loan from slot 0 to slot 1. All application and device work runs on CPU0.

## Observed behavior / 검증 결과

The development team and an independent verifier each completed 12 boots. Each team ran both FIFO and RR against two separate source trees, in three configurations per policy. The development runs used instruction counting. The independent positive RR two-CPU runs also exercised QEMU's default clock. [Native product objective](https://github.com/Romanof123/JNOX/issues/518) · [Counter prerequisite](https://github.com/Romanof123/JNOX/issues/516)

| Configuration | Current main native loan applications | Historical permit applications |
| --- | --- | --- |
| Default package, one CPU | Normal exits 73, 74, 17 | Normal exits 71, 72, 73 and terminal device zero |
| Startup guard, two CPUs | CPU1 acknowledged on its own stack and parked. Same three exits | CPU1 acknowledged and parked. Same three exits. The controller expired seq3 and kept the output low after receiving seq4 |
| Same guarded ELF, one CPU | PSCI returned −2 before the first application started | Same early refusal. The independent verifier measured zero protected journal entries and read zero from the device |

In a separate fault trial the debugger held CPU1 at its entry after CPU_ON succeeded. CPU0 waited 31,250,001 ticks on the 62.5 MHz counter, reported a timeout and parked. The startup acknowledgement and the virtual output both read zero. This covers loss of the reply with CPU0 and its timer running. The half-second threshold applies to this virtual startup guard. Physical fault-response timing remains open.

The [independent report](evidence/independent.en-ko.md) lists both source trees, the first observer failure, the instruction-level diagnostic and the fault trial. The [independent capture packet](evidence/independent.zip) includes both source patches, linked disassembly excerpts, UARTs, direct register and memory reads, checksums, and the replay scripts. Full guest RAM stayed in the verification lab. A fresh full run can reproduce the journal-to-RAM comparison.

개발팀과 독립 검증팀이 각각 12회 부팅했다. CPU1이 응답할 때만 앱을 시작했고, CPU가 하나인 경우와 CPU1 응답을 의도적으로 지연한 별도 시험에서는 앱 실행 전에 멈췄다. 과거 허가 채널 소스에서는 가상 장치의 최종 출력도 직접 읽었다. 현재 CPU1은 전용 스택에서 대기하며 실제 앱의 게시·소비·만료 판정은 CPU0에서 실행한다. [Development captures](evidence/development.zip) · [Native cross-core design](../smp-counter/native-cross-core-design.en-ko.md)

## Build and boot / 빌드와 부팅

From a clean checkout, build the existing loan producer, its reader, and the one-block checksum application.

```sh
out=$(mktemp -d)
sh sdk/native-aarch64/build.sh examples/native-loan/producer.c "$out/producer.elf"
sh sdk/native-aarch64/build-rust.sh examples/native-loan/reader/Cargo.toml "$out/reader.elf"
sh sdk/native-aarch64/build.sh examples/native-edf/batch.c "$out/checksum.elf"
python3 tools/build_native_el0.py --out "$out/fifo" --board virt --policy fifo \
  --elf "$out/producer.elf" --peer-elf "$out/reader.elf" --peer-elf "$out/checksum.elf" \
  --priority 7 --peer-priority 6 --peer-priority 4 --loan-route 0:1 \
  --peer2-arg=--blocks --peer2-arg=1 --secondary-startup
qemu-system-aarch64 -machine virt-6.2,gic-version=2,secure=off,virtualization=off \
  -cpu cortex-a72,cntfrq=62500000 -smp 2 -m 128M -accel tcg,thread=single \
  -icount shift=0,align=off,sleep=off -nodefaults -display none -monitor none \
  -no-reboot -serial stdio -kernel "$out/fifo/kernel.elf"
```

The guest parks after its terminal output. Use Ctrl+C to close the foreground emulator once the app exits have appeared.

For RR use a new package directory and `--policy rr --quantum-ticks 625000`. The secondary reports its own MPIDR, CNTFRQ, EL, SCTLR and stack through a private mailbox. Its release store echoes the context cookie. The secondary then waits in a masked WFE loop without further data accesses. CPU0 is the sole UART writer. The cookie correlates one boot and can repeat on deterministic runs. The startup timeout uses half a second of the primary architectural counter.

On a successful guarded boot, UART prints `NATIVE SECONDARY BOOT`, `ACK`, and `READY` before the first ELF. The three slots exit with statuses 73, 74, and 17. With `-smp 1`, the same guarded ELF reports `NATIVE SECONDARY FAIL PSCI -2` and parks before application startup. Omitting the packaging flag yields the ordinary single-core baseline. After terminal UART, a QMP observer can stop the machine and call `human-monitor-command` with `command-line="info registers"` and `cpu-index=1`. The observed PC should be at `jnox_native_secondary_park` or four bytes later. Compare SP to the ELF symbols `jnox_native_secondary_stack_bottom` and `jnox_native_secondary_stack_top`.

## Historical permit candidate

The three-role 44-byte permit protocol lives on candidate commit `7c9a0d75a9d5a55d9402f1017a762793529e4212`. Use its own sender, receiver, supervisor, SDK, kernel, permission routes, and 20 ms expiry. For a historical replay, check out the revision that introduced this guide in the main repository. The generator transfers six insertions at checked hook lines and copies both new module sources verbatim into a patch for the candidate. [Original permit candidate](https://github.com/Romanof123/JNOX/pull/388)

The roles were rebuilt from that commit for this trial. Their ELF hashes differ from the earlier frequency experiment. The startup evidence uses the exact package and UART hashes from each boot. The original 62.5 MHz publication/expiry criterion remains open. [Earlier frequency results](../permit-counter-profile/README.md) · [Release criterion](https://github.com/Romanof123/JNOX/issues/401)

```sh
main="$PWD"
main_before_guard=5e9e3b322dae51addc559bb11f1cd2458709d0c2
candidate="$out/permit-source"
git init -q "$candidate"
git -C "$candidate" fetch --depth=1 https://github.com/Romanof123/JNOX.git 7c9a0d75a9d5a55d9402f1017a762793529e4212
git -C "$candidate" checkout -q --detach FETCH_HEAD
python3 "$main/verification/native-secondary-startup/candidate_patch.py" \
  --main "$main" --base "$main_before_guard" --candidate "$candidate" > "$out/guard.patch"
git -C "$candidate" apply --check "$out/guard.patch"
git -C "$candidate" apply "$out/guard.patch"
cd "$candidate"
for role in sender receiver supervisor; do
  sh sdk/native-aarch64/build-rust.sh "examples/native-safety-channel/$role/Cargo.toml" "$out/$role.elf"
done
python3 tools/build_native_el0.py --out "$out/permit" --board virt --policy fifo \
  --elf "$out/sender.elf" --peer-elf "$out/receiver.elf" --peer-elf "$out/supervisor.elf" \
  --priority 7 --peer-priority 6 --peer-priority 4 --loan-route 0:1 \
  --ipc-route 2:0 --ipc-route 2:1 --safety-channel --safety-boundary \
  --arg arrival-same --peer-arg arrival-same --peer2-arg arrival-same --secondary-startup
```

Set `main` and `candidate` to the two checkout paths and `main_before_guard` to the revision immediately before the startup guard. The candidate's expected normal exit statuses are 71, 72, and 73. Its linked `jnox_virtual_permit_enable` is an eight-byte device state that QMP can read using `pmemsave` after the exits or the early refusal.

한국어 요약. `--secondary-startup`을 선택하면 CPU0이 CPU1의 시작 응답을 확인한 뒤 세 앱을 실행한다. CPU1은 전용 스택에서 인터럽트를 마스킹하고 대기하며, 앱과 장치 처리는 CPU0이 담당한다. CPU가 하나면 PSCI 오류 -2를 출력하고 앱 시작 전에 대기한다.
