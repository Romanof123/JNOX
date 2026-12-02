# Cross-core permit on the ordinary QEMU clock / 일반 QEMU 시계에서 측정한 두 코어 안전 IPC

Two Cortex-A72 vCPUs ran the frozen FIFO and RR workloads under multi-threaded TCG. Each guest ran the original three applications through exit. The observer recorded the CPU1 store that changed the queue tail from 3 to 4 and the counter read used by the controller on CPU0. Both CPUs used the 62,500,000 Hz architectural counter. P is the actual publication, C the opening expiry decision and D the deadline of the previously accepted sequence 3. [Acceptance conditions / 시험 기준](acceptance.md) · [System requirement / 요구사항](https://github.com/Romanof123/JNOX/issues/401)

| Policy | Publication bracket on virtual clock (ns) | Possible P ticks, inclusive | C | D | Opening queue |
| --- | ---: | ---: | ---: | ---: | --- |
| FIFO | 108,935,005–108,935,055 | 6,808,437–6,808,440 | 6,799,132 | 6,782,127 | Empty |
| RR | 111,405,600–111,405,640 | 6,962,850–6,962,852 | 6,964,973 | 6,947,007 | Handle 16, 44 bytes |

FIFO expired sequence 3 before the new frame was published. Under RR the new frame was already queued when the controller expired sequence 3. In both cases the virtual output fell and stayed low. The observed publication windows span 50 ns and 40 ns respectively and cover several 16 ns ticks. The decision and publication were both later than D in each boot. The bounds therefore exclude equality in these executions even without resolving P to one tick. These are instrumented virtual times. Physical timing and the exact simultaneous-arrival requirement remain open. [Earlier single-thread counted result / 계수 시계 측정](../publication/README.en-ko.md)

FIFO에서는 제어기가 이전 허가를 만료시켰을 때 큐가 비어 있었고 그 뒤 정상 프레임이 게시됐다. RR에서는 정상 프레임이 이미 대기 중이었지만 기존 허가 만료가 우선해 출력을 차단했다. 두 실행 모두 게시 범위 전체와 판정 시각이 기한 뒤에 있었다. 게시 명령 시각은 각각 50 ns와 40 ns 범위로 측정했다. 따라서 어느 실행도 게시·판정·기한이 같은 16 ns 틱에 들지 않았다.

## Independent checks and replay / 독립 검증 및 재현

The independent decoder checked all 38 CPU0 counter operands per boot against the virtual clock, matched all 167 protected journal rows against RAM, and checked the terminal device word and return values of all three applications. Its controls rejected 12 altered records per policy and exercised six synthetic tick-boundary cases. The protected journal retained every row. The separate scheduler diagnostic reported 194 omitted entries under FIFO and 189 under RR. [Observer source / 관측 코드](observer.c)

Extract the evidence into a fresh directory. From that directory, use Python 3 on Linux or WSL to run the following commands. The archive includes the raw runs, the exact executable images, and both decoders. 압축을 푼 디렉터리에서 아래 명령을 실행하면 두 부팅을 재현하고 변형한 기록에 대한 판정까지 확인할 수 있다. [Download evidence / 시험 원본](evidence.zip)

```sh
python3 -B replay.py .
python3 -B controls.py .
python3 -B independent/check.py .
python3 -B independent/controls.py .
```

Archive SHA-256 `160be72bce79918241705bdd1f01d4359d0794ffa477cc987cbbfa562fd72535`.
