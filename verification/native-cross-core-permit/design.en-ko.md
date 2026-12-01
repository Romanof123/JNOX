# Two-core permit workload integration

The three role binaries come from public guest revision `7c9a0d75a9d5a55d9402f1017a762793529e4212`. The package selects the original arrival-before or arrival-after calendar, FIFO or RR, the protected channel, the ordinary loan route 0→1 and the synchronous routes 2→0 and 2→1. Roles retain priorities 7, 6 and 4. The platform is one QEMU virt machine with two Cortex-A72 CPUs at 62.5 MHz. [Workload](https://github.com/Romanof123/JNOX/tree/7c9a0d75a9d5a55d9402f1017a762793529e4212/examples/native-safety-channel) · [System acceptance](https://github.com/Romanof123/JNOX/issues/518)

## Ownership and dependencies

| Resource | Owner and handoff |
| --- | --- |
| Producer P0 frame, kernel exception stack and idle wait | CPU1 alone enters/restores P0. The startup handshake publishes a fully initialized CPU1 context before EL0. |
| Controller P1, supervisor P2, scheduler, IRQ and idle | CPU0 alone runs the original fixed scheduler for local roles. It owns its vector and idle stacks. Each CPU uses its own physical timer comparator/interrupt route. |
| Synchronous endpoint table and token allocation | CPU0 alone executes the original `SyncIpc`. CPU1 posts its authenticated ordinary receive/reply request, then waits outside shared service transactions. CPU0 applies local completions and posts a remote completion for the same pending request. CPU1 copies the result into its own live SVC frame. |
| Loan PTEs, handle, ring head/tail, permissions, journal | Product loan implementation and one shared transaction. On publication the producer mapping loses write access and the broadcast TLB invalidation completes before the descriptor becomes visible. A normal CPU0 receive installs the read-only mapping. The original boundary works on the actual head. |
| Protected session and atomic ENABLE | CPU0 supervises, evaluates CHECK and drives the register. A PID0 information read and allowed producer loan callbacks share the transaction. The terminal safety close, mapping invalidation and device drive run on CPU0, including the CPU1-exit notification. |
| Ordinary role timeline | The supervisor releases epoch and barriers through the existing EL0 IPC calls. CPU1 shares the initialized clock domain, validates and copies its own userspace clock results, and blocks on the selected absolute deadline using its own counter/timer. |

The port reuses the startup gate, product pinned-dispatch code and shared mapping/loan transaction. The historical-only changes extend the CPU1 accepted SVC set, route cross-core synchronous requests to the original endpoint service and serialize the original safety hooks with the real publication. The entry point for CPU1 uses its kernel-owned pinned identity; all role permissions remain effective. A deterministic patch against the public historical revision carries only these hooks and shared files.

## Ordering

1. CPU0 initializes its address spaces, clock domain and protected session. The existing CPU1 startup gate must acknowledge or refuse before EL0. CPU1 must see the initialized admission and shared state before the first user SVC.
2. CPU1 publishes its sync request with release ordering and signals CPU0. CPU0 consumes once with acquire ordering and runs the original bounded endpoint state machine. CPU0 can continue with other roles while a receive is waiting. A later caller completion publishes result words and a request identity to CPU1 with release ordering. CPU1 rechecks the completion predicate after every wake and restores its own frame. No CPU waits for another CPU while holding the safety/loan transaction.
3. SVC 33–36 encloses role checks, mapping changes, publication bounds, head observation and the related kernel journal in the same transaction. The nonrecursive internal operations can share it. Targeted invalidation and its architectural completion precede publication. The protected SVC 60 opening operation holds the same transaction across its actual counter sample, old-permit decision, device store/readback, and queue-head read.
4. On CPU1 exit CPU0 acts on an authenticated terminal notification once. It closes any outstanding endpoint, revokes mappings and runs the original device shutdown on the output-owning CPU. The timer interrupt, idle wait, remote wake signal and terminal UART output run outside the loan transaction.

## Acceptance

For each of the FIFO 62.5 MHz cases, record actual CPU identity at the ordinary PID0 SVC 34 ring publication and PID1 SVC 60 CHECK. Reconstruct the queue from successful handle transfers. Before/after target labels are accepted only if the complete publication bracket actually precedes/follows the decision and the directly observed head is respectively handle 16/44 or empty. Rejoin the sequence-3 accepted issue, enabled output, valid staged sequence 4, original receiver bytes, private rejection, in-CHECK device fall, zero terminal readback and exits 71/72/73. Keep RR and default/count0 results distinct. An early/late control cannot satisfy the reference equality requirement.

After the FIFO/ RR controls, run the existing arrival-same calendar once under each policy and clock at 62.5 MHz. Retain B, A, C and D and all three signed deviations in the first captures. Exact equality requires queue history, old-permit fault and device fall plus B = A = C = D. A wider bracket that touches D while C = D remains inconclusive. Keep default-clock and counted results independent.

CPU1 불기동·응답 누락은 사용자 앱 진입 전에 거부한다. CPU1은 송신자 문맥과 자신의 시스템 호출 복귀를 소유하고 CPU0은 감독·제어·장치 출력을 소유한다. 게시 시 쓰기 권한 회수와 TLB 무효화를 완료한 뒤에만 큐에 보인다. 만료 검사와 실제 큐 선두 관측을 같은 동기화 구간에서 수행한다. 최종 검증은 실제 코어·바이트·핸들·출력 하강·정상 종료를 확인한다.
