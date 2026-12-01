# Independent historical permit verification, #518

Eight native two-vCPU boots placed sequence 4 on the requested side of CPU0's protected check. Four showed a queued 44-byte grant when the controller opened the check. Four showed an empty queue and a subsequent real publication. Every controller latched the expiry of the previously active sequence 3, lowered the virtual output and later rejected the fresh sequence 4. Two one-vCPU controls reproduced both outcomes.

## What each boot measured

The ordinary producer, controller and supervisor binaries were rebuilt independently. Their bytes and SHA-256 identities occur in the corresponding kernel, launch receipts and boot UART. Each run recorded the physical memory from the linked kernel start through its stack top and independently read the linked eight-byte virtual output register through QEMU. The guest used a 62,500,000 Hz architectural counter, Cortex-A72 and the virt-6.2 machine with GICv2. The stock emulator reported QEMU 6.2.0, Ubuntu package 1:6.2+dfsg-2ubuntu6.31.

B and A are the protected counter readings around sequence 4 publication. C is the operand of the actual check that latched the prior permit's expiry. D is the independently accepted issue count for sequence 3 plus 1,250,000 counts, or 20 ms. The gap below is A−C for early publication and B−C for late publication. One count is 16 ns. All early rows had opening head `[1,16,44]` for a single item with handle 16 and length 44. All late rows had `[0,0,0]`.

| vCPUs | Guest clock and TCG | Scheduler | Sequence 4 | Gap (counts) | C−D (counts) |
|---:|---|---|---|---:|---:|
| 1 | counted, single thread | FIFO | early | −61,686 | 135 |
| 1 | counted, single thread | RR | late | 62,642 | 146 |
| 2 | counted, single thread | FIFO | early | −61,873 | 146 |
| 2 | counted, single thread | FIFO | late | 62,557 | 145 |
| 2 | counted, single thread | RR | early | −61,879 | 153 |
| 2 | counted, single thread | RR | late | 62,550 | 152 |
| 2 | default, multiple threads | FIFO | early | −57,776 | 8,017 |
| 2 | default, multiple threads | FIFO | late | 64,149 | 4,449 |
| 2 | default, multiple threads | RR | early | −57,410 | 7,320 |
| 2 | default, multiple threads | RR | late | 61,867 | 4,720 |

The linked kernel recorded CPU1 for PID0's successful acquire and publication. It recorded CPU0 for PID1's read-only receive and release, the protected check, its opening head and the output transitions. The oracle walked each role's actual page tables in captured RAM. Both copies of the producer's staged frame, the receiver's private 44-byte copy and the protected snapshot agreed. The field values and CRC-32 over the first 40 bytes also agreed. Successful handles 4, 8, 12 and 16 each had a user-RW mapping, writer revocation, user-RO mapping to the same physical page and release. Every role's terminal loan page-table entries were invalid.

The controller acknowledged sequence 3 as active and the supervisor observed the enabled output before sequence 4 was staged. Every ordinary boot recorded a rise and a subsequent fall inside the protected expiry check. Both the terminal aperture and separate device read returned zero. The sender, controller and supervisor exited with 71, 72 and 73. Every run retained all 167 protected safety events and 16 mapping transitions. Each SMP run also retained all 18 cross-transaction rows. The bounded scheduler trace dropped 188 entries on counted SMP, 190 on default SMP and 229 or 233 on one vCPU. These drops limit reconstruction of a complete scheduler history.

## Independent physical observations

A separate read-only debugger boot watched the fourth grant in the unchanged counted FIFO early image. After the three earlier commits, the direct register was 1 and only the writer held a valid leaf. Seven stops followed CPU1's writer revocation and CPU0's read-only map and release. Each stop at the linked VAE1IS instruction was paired with a stop after DSB ISH and ISB. The linked routine and stop records show the writer's leaf cleared before reader access, a read-only reader leaf on the same physical page `0x4026f000`, and all leaves clear on release. The ASID/VA operands were `0x0001000000001600` and `0x0002000000001600`. Both CPUs ran at EL1 in those stops. The boot reached normal exits and a direct final zero. Debugger stops perturb timing, so the timing table uses the separate ordinary boots.

In a second diagnostic boot with identical kernel bytes, the debugger allowed three grants to commit and confirmed output 1. At sequence 4's existing writer-revocation lookup, it substituted an absent lookup status in one register. CPU1 reached the existing mapping-fault path. CPU0 entered its terminal output routine with a physical virtual-register reading of 1, returned with a reading of 0, and retained the emergency record `[1,18125650,18125650,1,0]`. The protected owner became the poison sentinel, the guest reported fault 34 and the terminal read again returned zero. This tests software handling of an emulated lookup failure with a responsive CPU0. The observed transfer does not identify the wake source. A stalled output owner and physical equipment remain outside this experiment.

## Preserved exceptions and scope

The original counted-SMP RR assessor assumed three RR budgets on CPU0. The frozen scheduler pins PID0 to CPU1 and initializes CPU0's budgets to `[0,625000,625000]`. Both affected first assessments remain in the packet with their original UART and RAM. Reapplying the corrected rule to those original captures passed. Three exploratory debugger boots also remain. The first could not read MPIDR from this GDB stub. The second exposed an invalid fixed ordering assumption after six stops. The third captured 24 stops and timed out. The targeted observation obtained full sequence 4 coverage by watching its attribution entry and correlating the actual stopped CPU thread with QEMU CPU affinity.

No run above attained the original #401 requirement `B=A=C=D`. The ordinary matrix covers strict early and late timings. The offline oracle also exercised a same-value case, two boundary-touch cases, a straddling case and the two strict cases. Nineteen deliberately corrupted evidence checks were rejected. These results support the #518 virtual historical cross-core control and the bounded injected error response. They do not qualify a physical device, establish exhaustive interleavings or demonstrate 16 ns equality.

## Replay and identity

Unpack the archive and run `python3 -B replay.py` from its root. Python 3.9 or later and its standard library suffice. Replay verifies the SHA-256 inventory, recomputes the ordinary and supplemental results and compares the full and compact JSON. Original capture commands retain their historical paths as evidence. Offline replay reads the adjacent packet files.

The public base is `7c9a0d75a9d5a55d9402f1017a762793529e4212`. The applied patch SHA-256 is `1d41e5d87dffd49083e428e217b7aef9a691fbe7e01e19b61d119922979b2e2a`. The independently reconstructed Git tree is `b82eb40b72076635947411fab080e08e432b4a35`. Both diagnostic boots used the same ELF with SHA-256 `702cf68a28e3162fbad36c2f873562323163f92b9c157c424a60dcc8d243068b`. The packet includes the prospective criteria, raw records, decoder and original failures.

## 한국어 결과

독립 재빌드한 두 CPU 게스트 8회에서 FIFO·RR과 두 가지 QEMU 시계 설정 모두 실제 검사 전후의 게시를 확인했다. 먼저 게시한 4회에는 검사 시점의 큐 선두에 핸들 16과 길이 44가 기록됐다. 나중에 게시한 4회에는 큐가 비어 있었다. CPU1 송신자가 쓰기 매핑을 회수한 뒤 CPU0 제어기가 같은 물리 페이지를 읽기 전용으로 받아 해제했다. 송신·수신·보호 기록의 44바이트와 CRC가 일치했다. 제어기는 앞서 활성화된 seq3의 만료를 기록하고 출력을 내렸다. 이후 seq4는 재활성화하지 못했다. 1 CPU 대조군 2회에서도 같은 기능 결과를 확인했다.

열 번 모두 보호 이벤트 손실 0건, 정상 종료 코드 71·72·73, 최종 가상 출력 직접 읽기값 0을 확인했다. 일반 스케줄러 진단 로그의 손실 수는 위에 별도로 기록했다. 읽기 전용 관찰에서는 TLB 무효화 전후의 실제 실행 코어·피연산자·페이지 권한을 확인했다. 별도의 가상 매핑 조회 오류 실험에서는 CPU1이 오류를 감지한 뒤 CPU0이 값 1을 0으로 내리고 오류 34로 종료했다. 이 결과의 범위는 CPU0이 응답하는 가상 장치에 한정된다. 기존 #401의 정확한 16 ns 동시성, CPU0 정지 및 실물 장치 동작은 입증되지 않았다. 최초 RR 판정 오류 두 건과 탐색용 디버거 중단 세 건을 원본과 함께 보존했다.
