# Independent permit publication and expiry verification

At 10 kHz, one FIFO boot and one RR boot each observed **B = A = C = D = 966**. Two independent rebuild boots reproduced the same values. The publication completed first, the protected opening CHECK saw one 44-byte grant with handle 16, and the real virtual device register fell from high to low within tick 966. Each tick spans 100 µs on this engineering clock. The selected 62.5 MHz reference still has an open exact-equality criterion. [Experiment #514](https://github.com/Romanof123/JNOX/issues/514) · [Reference acceptance #401](https://github.com/Romanof123/JNOX/issues/401)

10 kHz의 FIFO·RR 최초 시험과 각 독립 재빌드 시험에서 게시 전후와 만료 판정이 모두 D = 966이었다. 게시가 먼저였고 판정 때 핸들 16의 44바이트 프레임이 대기했다. 같은 틱에 가상 출력이 실제로 내려갔다. 이 결과의 시간 분해능은 100 µs이다. 원래 62.5 MHz의 정각 게시·판정 인수는 열려 있다.

## Results

Each timing cell gives `(B−D, A−D, C−D)` in raw ticks. All eight counted cells reproduced on a fresh build. Each default-clock cell was measured once in the initial matrix.

| Counter | Clock | FIFO | RR | Tick width |
| --- | --- | --- | --- | --- |
| 62.5 MHz | shift 0 | (+286, +418, +813) | (+405, +537, +956) | 16 ns |
| 62.5 MHz | default | (+4139, +4404, +12096) | (+6297, +6603, +15512) | 16 ns |
| 1 MHz | shift 0 | (+4, +6, +13) | (+5, +7, +13) | 1 µs |
| 100 kHz | shift 0 | (0, 0, +1) | (0, 0, +1) | 10 µs |
| 10 kHz | shift 0 | (0, 0, 0) | (0, 0, 0) | 100 µs |

The four additional 10 kHz offset controls all checked at D = 966. Both policies published at 956 with the grant visible at the check, and at 976 with the queue empty at the check. In all 22 guest captures the same ordinary handles were acquired, published, dequeued and released. The protected old-sequence-3 fault preceded the output fall and receiver rejection. All 3,674 protected event records matched between raw RAM and UART. The no-loss assertion uses the protected safety journal.

## Evidence

- A separate build cache produced three fresh application ELFs and five kernel configurations at guest revision `7c9a0d75a9d5a55d9402f1017a762793529e4212`. All eight repeat boots ran serially on one stock Cortex-A72 virtual CPU. The launches used the same QEMU binary SHA-256 `0a63468782d096485932acf6aa0a69d358b3e3a6f68f655e960e9f5e3fc578d8`. Rebuilding from another checkout path changed full ELF hashes. The allocated executable instruction bytes of each role and each corresponding kernel matched across the two cohorts. All eight repeat outcome tuples, frame hashes, queue heads and output brackets matched. [Guest source](https://github.com/Romanof123/JNOX/tree/7c9a0d75a9d5a55d9402f1017a762793529e4212)
- The launch selects the frequency with the architectural CPU property before reset. In this kernel the boot path executes `MRS CNTFRQ_EL0` and saves the result into `CLOCK_DOMAIN`. The independent reader inspected the linked kernel's AArch64 instructions, checked its captured `CLOCK_DOMAIN.1`, the kernel boot event, all three process header frequencies and the package arguments. It found one frequency read and zero frequency writes in each kernel's executable code. QEMU divides virtual nanoseconds by its configured counter period when reading CNTPCT. All four frequencies divide one GHz exactly. [Guest clock initialization](https://github.com/Romanof123/JNOX/blob/7c9a0d75a9d5a55d9402f1017a762793529e4212/kernel/src/native_el0.rs#L931-L939) · [QEMU clock period](https://github.com/qemu/qemu/blob/v6.2.0/target/arm/cpu.c) · [QEMU counter read](https://github.com/qemu/qemu/blob/v6.2.0/target/arm/helper.c)
- The protected expiry predicate compares age and frequency using a physical 20 ms interval. The prior wire issue, its successful seq3 COMMIT, private receiver state, full frame bytes and the 20 ms wire validity all agreed. D is that accepted issue plus 1,250,000, 20,000, 2,000 or 200 ticks. The raw scheduler's first retained decision in RAM and UART showed all three initial RR budgets at 625,000, 10,000, 1,000 or 100 ticks respectively, each 10 ms. FIFO initialized all three budgets to zero. [Protected expiry and counter samples](https://github.com/Romanof123/JNOX/blob/7c9a0d75a9d5a55d9402f1017a762793529e4212/kernel/src/native_safety_channel.rs)
- The reader walked each role's private three-level guest page table from the linked kernel symbols. It matched the sender's staged/retried 44 bytes, kernel snapshot and receiver, checked CRC, and verified prior enable from the receiver and supervisor. EVENT 11 provided B/A around successful publication, and the protected EVENT 3 operand matched EVENT 12 and the direct queue observation in the same controller CHECK. The serial ordering distinguished publication before CHECK from CHECK before publication even when the raw ticks tied. In every boot the final grant was enqueued, dequeued to zero, released, privately rejected with status 17, and skipped COMMIT. The dedicated register dump and terminal kernel RAM both showed low. [Measurement contract](https://github.com/Romanof123/JNOX/blob/7c9a0d75a9d5a55d9402f1017a762793529e4212/docs/native-safety-boundary-bench.en-ko.md)
- Six arithmetic controls checked straddling/touching brackets, late CHECK, early publication and a shared wrong tick. Six modified copies of a real capture exercised the parser after the affected input hashes had been recomputed. Rejections covered a forged printed operand, rescaled printed frequency and launch metadata, relabeled scheduler policy, false queue visibility mirrored in RAM and UART, an inconsistent device readback and modified protected frame bytes. [Control outcomes](negative-results.json)

## Offline replay

The following commands use standard-library Python 3. Each cohort directory supplies `runs/<boot>` and `cache/apps/{sender,receiver,supervisor}.elf`. Run `compare.py` after saving the three JSON results in the repeat cohort directory as shown. The JSON contains portable run names and hashes.

```sh
python3 -B independent.py primary-cohort > repeat-cohort/developer-replay.json
python3 -B independent.py repeat-cohort > repeat-cohort/independent-replay.json
python3 -B negative.py repeat-cohort > repeat-cohort/negative-results.json
python3 -B compare.py primary-cohort repeat-cohort > repeat-cohort/summary.json
```

[Independent offline decoder](independent.py) · [Exact results by boot](developer-replay.json) · [Fresh rebuild results](independent-replay.json) · [Cross-cohort and control results](summary.json)
