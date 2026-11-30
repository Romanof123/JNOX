# Two-vCPU counter observations / 2코어 카운터 독립 검증

An independent rebuild and two cold boots reproduced the prospective handoff on QEMU 6.2.0. The developer and independent cohorts each captured 64 generations per profile. Across the four UARTs, all 1,020 adjacent cross-core observations increased strictly. No tie or reversal occurred. Each CPU read 62,500,000 Hz from CNTFRQ_EL0. One tick represents 16 ns of the guest counter.

| Cohort | QEMU TCG profile | CPU0 bracket A→C, ticks | CPU1 bracket B→D, ticks | Causal comparisons |
| --- | --- | ---: | ---: | ---: |
| Development | Fixed instruction count, single thread | 2–2 | 2–2 | 255 |
| Independent | Fixed instruction count, single thread | 2–2 | 2–2 | 255 |
| Development | Default clock, multiple threads | 146–2,728 | 147–1,814 | 255 |
| Independent | Default clock, multiple threads | 147–3,710 | 147–2,589 | 255 |

CPU0 reads A and publishes its generation. CPU1 acquires it, reads B and acknowledges. CPU0 acquires the acknowledgment, reads C and publishes the return. CPU1 acquires the return, reads D and publishes completion. CPU0 acquires completion before its next A. This gives 192 comparisons inside the generations and 63 across generation boundaries per boot. The brackets capture guest handshake duration. Physical skew, host simultaneity and the three-role IPC condition in #401 remain unmeasured.

## Executed image

Both CPUs ran at EL1. Their MPIDRs were 0x80000000 and 0x80000001. PSCI CPU_ON64 was issued by HVC at 0x40200328, returned 0 and delivered context 0x504349 to secondary entry 0x40200034. The linked disjoint 4 KiB stacks ended at 0x40202000 and 0x40203000. Live SPs were 0x40201fe0 and 0x40203000. On both CPUs SCTLR_EL1.M and SCTLR_EL1.C were clear. The payload accessed its naturally aligned handshake words in the same guest physical RAM without configuring translation tables.

Disassembly identifies four counter reads. A and C execute at 0x40200390 and 0x402003d0. B and D execute at 0x402001c8 and 0x40200208. Each executes DSB SY, ISB, MRS CNTPCT_EL0 and ISB, writes the sampled counter to its row, and then publishes the generation with STLR, DSB SY and SEV. Each recipient checks the matching generation with LDAR. CPU0 prints the retained rows after it acquires the final completion.

The QEMU system binary matched Ubuntu package `qemu-system-arm 1:6.2+dfsg-2ubuntu6.31`'s installed checksum. The two boots selected `virt-6.2`, two Cortex-A72 vCPUs, and 128 MiB of RAM. The counted profile used QEMU's single TCG thread with `-icount shift=0,align=off,sleep=off`. The default profile explicitly selected multiple TCG threads. Both cohorts' whole ELF files differ at six bytes, offsets 67723–67728, in a generated object filename in the ELF string table. Their loadable bytes and memory layouts match.

## Offline replay

From this directory, extract the evidence packet and run the independent parser for each cohort. The parser verifies the archived ELF, source digests, launch profile, raw output, and mutations for affinity, frequency, SP, generation, missing rows and relabeled profiles. Separate synthetic controls introduce one tie and one backward edge.

```sh
capture=$(mktemp -d)
unzip -q ../evidence/captures.zip -d "$capture"
python3 independent.py --root "$capture" --source .. --cohort development
python3 independent.py --root "$capture" --source .. --cohort independent
```

## 한국어

독립 빌드 후 QEMU에서 두 프로필을 한 번씩 부팅했고, 개발 측 원본 UART 두 개도 별도 분석기로 재검사했다. 각 부팅의 64회 핸드셰이크에서 코어 간 인과관계 255개를 비교했다. 네 번의 부팅에서 비교한 1,020개 모두 카운터 값이 증가했다. 두 코어의 CNTFRQ_EL0 실측값은 각각 62,500,000 Hz였고, 코어 번호·전용 스택·PSCI 기동 인수도 일치했다.

단일 TCG 스레드의 고정 명령 수 모드에서 양쪽 관측 구간은 모두 2틱이었다. 다중 TCG 스레드의 기본 시계에서는 독립 실행 기준으로 CPU0가 147–3,710틱, CPU1이 147–2,589틱이었다. 이는 순차 인계의 관측 구간이다. 실물 코어의 시계 오차 상한과 세 역할의 IPC 동시 만료 조건은 별도 검증 대상이다.
