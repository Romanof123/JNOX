# Two-vCPU physical counter probe / 두 vCPU 물리 카운터 시험

Two independent builds each booted under both QEMU clock profiles at 62.5 MHz. All 1,020 causal comparisons between the CPUs increased. Each CPU ran at EL1 with its own stack and reported that its MMU and data cache were disabled. The protected three-application permit path has its own [open release criterion](https://github.com/Romanof123/JNOX/issues/401).

| Clock and TCG threads | Development CPU0 round trip | Independent CPU0 round trip | Development CPU1 round trip | Independent CPU1 round trip |
| --- | ---: | ---: | ---: | ---: |
| Instruction-count, single | 2 ticks | 2 ticks | 2 ticks | 2 ticks |
| Default, multi | 146–2,728 ticks | 147–3,710 ticks | 147–1,814 ticks | 147–2,589 ticks |

Each tick spans 16 ns of the guest counter. The ranges are the smallest and largest observed round trips. Each of the four boots included 64 handshakes, with 255 adjacent cross-core comparisons including the transitions between generations. This experiment measures causal order on a virtual platform. Physical clock skew, worst-case latency and production IPC timing require their own measurements.

The full ELF files differed in six bytes of the non-loadable symbol string table containing GCC's temporary object name. Both loadable segments matched in bytes, addresses, sizes, flags and alignment. Both original ELFs and all four raw UARTs are in the [capture packet](evidence/captures.zip). The [per-boot results](evidence/results.json) include the raw-stream identities and the counts of ties, reversals and strict increases.

The [independent report](independent/README.md) traces the counter and synchronization instructions in the executed image. The [native integration proposal](native-cross-core-design.en-ko.md) defines the next experiment with three ordinary applications, cross-core buffer ownership and output checks.

두 팀이 각각 빌드한 뒤 두 시계 구성으로 부팅했다. 양쪽 코어에서 읽은 주파수는 62.5 MHz였고, 코어 간 전달 전후 1,020건 모두 카운터가 증가했다. 기본 시계의 왕복 폭은 실행마다 달랐다. 이 값으로 실제 앱의 IPC 마감시간이나 두 물리 코어의 시계 오차를 확정할 수 없다.

This standalone AArch64 guest observes causal ordering of the physical counter on QEMU 6.2 `virt-6.2`. CPU0 starts CPU1 using PSCI CPU_ON over HVC. The guest records each CPU's MPIDR, CNTFRQ, current EL, entry and active stack pointers, and SCTLR_EL1. The linker allocates a separate 4 KiB stack for each CPU. CPU0 zeroes BSS before bringing up CPU1. / 이 독립 실행 게스트는 QEMU 6.2에서 PSCI로 CPU1을 시작하고, 62.5 MHz 카운터를 양쪽에서 직접 읽습니다. 실행 레벨과 MMU·캐시 상태, 코어 식별자와 독립 스택을 기록합니다.

Run the following from this directory on Linux or WSL with Python 3.9+, AArch64 GNU GCC/binutils and QEMU system AArch64 6.2. Each build and boot needs a new output directory. Boots finish with PSCI SYSTEM_OFF. / 아래 두 부팅은 같은 ELF로 순서대로 실행합니다. 각 부팅의 원본 UART와 오류 출력, 실행 인자와 SHA-256이 기록됩니다.

```sh
python3 run.py build trial/build
python3 run.py boot trial/build count0-single trial/count0
python3 run.py boot trial/build default-multi trial/default
python3 run.py check trial/count0
python3 run.py check trial/default
python3 controls.py trial/count0
```

Each of 64 generations starts with CPU0 reading A and releasing a request. CPU1 acquires it, reads B and releases the acknowledgement. CPU0 acquires it, reads C and releases the return. CPU1 acquires it, reads D and releases completion before the next generation. Each handoff uses LDAR/STLR, DSB SY and SEV/WFE. Each CNTPCT read is preceded by DSB SY and ISB and followed by ISB. CPU0 emits all sample rows after the final handshake. In the UART, `S generation A B C D` contains raw ticks. The checker reports signed differences, strict increases, ties and reversals, including the widths C−A and D−B. It preserves any reversals in the result and returns a failing status. / 샘플마다 A·C는 CPU0, B·D는 CPU1의 실제 판독값입니다. 양방향 전달 간격과 두 왕복 구간을 원본에서 읽습니다.

The counted profile uses one TCG thread and shift zero. The default-clock profile uses multithreaded TCG. These observations apply to handoffs of this guest. The production permit's publication and expiry remain separate measurements under [#401](https://github.com/Romanof123/JNOX/issues/401). / 이 결과의 적용 범위는 [#516의 카운터 실험](https://github.com/Romanof123/JNOX/issues/516)입니다.

## Replay the recorded boots / 공개 원본 판독

From this directory, extract both teams' original captures and verify their internal checksums. The independent decoder reads the ELF instructions and stack symbols, the capture receipts and the UART. The ELF comparison identifies every changed file byte and compares the complete loadable segments.

```sh
capture=$(mktemp -d)
unzip -q evidence/captures.zip -d "$capture"
(cd "$capture" && sha256sum -c SHA256SUMS)
python3 independent/independent.py --root "$capture" --source . --cohort development
python3 independent/independent.py --root "$capture" --source . --cohort independent
python3 independent/compare_builds.py "$capture/development/build/probe.elf" "$capture/independent/build/probe.elf"
```
