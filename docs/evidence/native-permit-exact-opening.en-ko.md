# Native permit expiry at the deadline / 허가 만료 정각의 게스트 측정

Eight cold boots of the locally tested single-vCPU AArch64 QEMU guest observed the protected CHECK at the accepted permit's expiry deadline. FIFO and round-robin (RR) each completed two runs with the next grant already queued and two with it published after the decision. In all eight, the expired sequence 3 stayed latched and virtual ENABLE fell within 9–10 counter ticks (144–160 ns) after CHECK. [Per-boot observations and image hashes](native-permit-exact-opening.json) · [Acceptance criteria #401](https://github.com/Romanof123/JNOX/issues/401)

단일 가상 CPU의 AArch64 QEMU 게스트를 콜드 부팅해 만료 정각에 실제 CHECK가 실행된 사례를 8회 관측했다. FIFO와 RR 각각에서 다음 허가가 이미 큐에 있는 경우와 판정 뒤에 게시된 경우를 두 번씩 확인했다. 8회 모두 이전 허가 순번 3이 래치되고 CHECK 뒤 9~10틱 안에 가상 ENABLE이 내려갔다.

| Policy and publication order | Exact-deadline boots | Queue at the exact CHECK | CHECK to virtual output fall |
| --- | ---: | --- | --- |
| FIFO, before expiry | 2 | Next grant present | 9–10 ticks |
| RR, before expiry | 2 | Next grant present | 9 ticks |
| FIFO, after expiry | 2 | Empty | 9 ticks |
| RR, after expiry | 2 | Empty | 9 ticks |

The retained series contains sixteen cold boots of measured source `42dcb8208a42bf96db4dca5af8a15138e666acc1`, tree `e66ab8f549c96d9b375d6a352d8da68a09302bc4`. Alongside the eight exact results, four instruction-clock boots sampled 2–51 ticks late. Four ordinary-clock controls sampled 4,395–7,262 ticks late. In every boot, the gate started open on generation 1, sequence 3. The next grant was rejected, no later commit was observed, and virtual ENABLE was low at the terminal reading. Each boot exceeded the 5 ms completion-gap target somewhere in its run. [Timing and output observations](native-permit-exact-opening.json)

나머지 8회 중 명령어 시계에서 4회는 2~51틱, 일반 시계에서 4회는 4,395~7,262틱 늦었다. 전체 16회의 종료 시점에 출력은 모두 0이었고 다음 순번의 커밋은 관측되지 않았다. 각 부팅에서 검사 완료 간격이 5 ms를 넘은 구간이 있어 이 요건은 미완료다.

The retained replay matched 272 queue observations with loan operations and 2,672 safety events with the saved kernel state. The general scheduler journal dropped 229–233 rows per boot. This release record publishes selected scalar results and artifact identities from the local campaign. Its public code base is the draft #388 branch at `7c9a0d75a9d5a55d9402f1017a762793529e4212`. The tested local tree differs from that public code. The evidence update contains documentation only, and the independent replay used the original campaign artifacts. [Public source base](https://github.com/Romanof123/JNOX/commit/7c9a0d75a9d5a55d9402f1017a762793529e4212) · [Clock disposition](../../verification/native-permit-arrival/clock-contract.en-ko.md)

공개 자료에는 로컬 실행의 관측값과 해시를 수록했다. 원래 실행 자료를 다시 판독해 대여 연산과 큐 관측 272개, 안전 이벤트와 커널 상태 2,672개를 대조했다. 일반 스케줄러 저널은 부팅당 229~233행이 유실됐다. 실제 측정에는 위의 로컬 소스 트리를 사용했다. 이 문서 변경의 공개 기준은 #388이며, 공개 소스로 새로 실행한 결과는 없다.

#401 item 3 has observed CHECK-at-deadline evidence for both publication orders on this instruction-clock profile. Item 5 requires publication and CHECK at that same deadline. It remains open as a release criterion, along with ordinary-clock exact alignment, physical-target timing and worst-case response. [Bounded equality conclusion / 동시성 판정 범위](../../verification/native-permit-arrival/clock-contract.en-ko.md)
