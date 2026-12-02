# The 44-byte seq4 publication has a counted-clock lower bound

For the frozen two-CPU permit guest, the successful seq4 publication requires **at least 1,518 guest instructions between B and the ring publication P**. At `-icount shift=0` this is at least 1,518 ns of virtual instruction time. At 62.5 MHz, a tick spans 16 ns. Regardless of the starting phase, **A − B ≥ 94 ticks**. The six retained FIFO/RR counted captures all meet this conservative bound.

#401 requires the real seq4 publication and the opening CHECK to occur at the expiry of the previously accepted seq3, with valid data, ordering and inhibition evidence. D is the seq3 issue plus 1,250,000 counter ticks (20 ms). The existing publication observer proves the store occurred at D through its two samples only when B = A = D. A separately qualified observer of the store could in principle narrow a wider bracket. C is the counter operand that the controller actually passed to its expiry check. [Original acceptance](https://github.com/Romanof123/JNOX/issues/401) · [Protected bracket definition and prior clock results](https://github.com/Romanof123/JNOX/tree/main/verification/permit-counter-profile)

## Linked path and counter samples

1. In CPU1's SVC34 handler, an ISB and `MRS CNTPCT_EL0` record B before calling `LoanIpc::publish`. The successful callback revokes PID0's writable mapping, then zeroes bytes 44 through 4095 of its 4 KiB backing page. In the captured transaction, handle 16 was slot 0. Its PTE identified physical page `0x4026f000`, matching the linked backing symbol. No other role held a mapping at writer revocation.
2. The linked `memset` first clears four bytes to reach eight-byte alignment. The remaining 4,048 bytes require 506 iterations. Each iteration executes `STR x11,[x9],#8`, `CMP x9,x8`, and `B.CC` back to the store, including the final fall-through branch. Counting only those instructions gives 506 × 3 = 1,518. Argument preparation, the alignment prefix, revocation, barriers and all later work add to this count. The number of iterations depends on the message length and linked implementation. The previous tail contents do not shorten this loop.
3. The real ring publication P is `STLR x8,[x10]` to the tail at channel offset `0x90`, after the descriptor cell has been written. The handler samples A after the publication function returns. The same ticket protects the CPU1 publication and CPU0 SVC60 opening CHECK. If CPU0 gets it first, C executes before B and the entire tail-clear loop. If CPU1 gets it first, P precedes A, then 15 instructions run from immediately after A through the call to log event 11. At least the logger's first instruction also executes before CPU1 releases the ticket. Thus this ordering gives **C ≥ A + 1 tick** on the counted clock. Serialization orders operations. The linked instruction counts and the clock model provide the numerical separations.

| Instruction | FIFO PC | RR PC |
|---|---:|---:|
| B, CPU1 counter read | `0x402039e0` | `0x402039e4` |
| Eight-byte clear loop | `0x4020dc9c` | `0x4020dca0` |
| P, CPU1 release store to ring tail | `0x402061b8` | `0x402061bc` |
| A, CPU1 counter read | `0x40203a08` | `0x40203a0c` |
| C, CPU0 opening counter read | `0x40205174` | `0x40205178` |

QEMU's installed 6.2 system manual defines a counted guest instruction as advancing virtual time by 2^N ns for shift N. The selected Arm counter advances once per 16 virtual ns. These conclusions apply to the frozen two-CPU guest under the recorded single-thread TCG counted configuration. The original one-CPU reference and default MTTCG clock retain their separate acceptance criteria. Physical Cortex-A72 timing requires its own observations. No numerical P timestamp was sampled in these runs. [QEMU 6.2 invocation definitions](https://github.com/qemu/qemu/blob/v6.2.0/qemu-options.hx) · [Arm counter model](https://github.com/qemu/qemu/blob/v6.2.0/target/arm/helper.c)

## Recorded counter ticks

A follow-up on the same ELFs measured the ring-tail store directly under FIFO and RR. The debugger changed the timing of those boots. The table below retains the original uninstrumented observations. 같은 ELF에서 링 꼬리 저장 시각을 직접 관측한 후속 시험과 원래 부팅의 시각을 각각 확인할 수 있다. [Store measurement and independent replay / 실제 저장 시각과 재검증](../publication/README.en-ko.md)

| Policy | Arrival calendar | B − D | A − D | C − D | A − B | Opening head |
|---|---|---:|---:|---:|---:|---|
| FIFO | before | −61,861 | −61,727 | 146 | 134 | handle 16, 44 bytes |
| FIFO | same | 202 | 451 | 686 | 249 | handle 16, 44 bytes |
| FIFO | after | 62,702 | 62,835 | 145 | 133 | empty |
| RR | before | −61,860 | −61,726 | 153 | 134 | handle 16, 44 bytes |
| RR | same | 202 | 454 | 697 | 252 | handle 16, 44 bytes |
| RR | after | 62,702 | 62,835 | 152 | 133 | empty |

In the FIFO and RR same-calendar UART files, line 116 contains B and A, line 120 contains C, line 121 records the opening head, line 201 identifies the producer's successful loan operation, and line 220 records the actual writer revocation. The checker also authenticates the per-event CPU bytes, ELF, QEMU binary identity and clock arguments. The JSON identifies every other run's raw line numbers. [FIFO UART](../jnox-ipc520-permit/out/runs/matrix-count0-fifo-arrival-same/uart.bin) · [RR UART](../jnox-ipc520-permit/out/runs/matrix-count0-rr-arrival-same/uart.bin) · [Six ELF and UART results](observed.json)

**Remaining observation.** The archive determines the instruction address and bounds of P. A narrowly scoped virtual check could witness the actual tail transition on the unchanged ELF. Pre-register CPU1, seq4 handle 16, the P PC, the tail address and old/new tail 3→4. Verify the stored descriptor identifies handle 16 and CPU0 independently observes the original CHECK operand. A host observer that supplies a time for P must bracket the modeled store with readings from the same QEMU virtual clock as CNTPCT, establish its update granularity and record its instrumentation. A debugger stop or a host wall-clock timestamp alone provides no tick measurement. For the counted profile, that observation would validate store identity and potentially narrow P's bracket. The linked lower bound already excludes an exact collision on this path.

**Offline replay.** Tree `b82eb40b72076635947411fab080e08e432b4a35` uses original three-role source `7c9a0d75` and historical integration patch SHA-256 `1d41e5d87dffd49083e428e217b7aef9a691fbe7e01e19b61d119922979b2e2a`. Run `python3 check_bound.py --runs /path/to/out/runs --out replay.json` with GNU AArch64 objdump. The six full ELF hashes are pinned. The checker rejected a changed ELF, a counted run relabeled as multi-threaded, and a forged zero-width bracket even with its UART digest recomputed. [Checker](check_bound.py)

## 한국어

고정된 2코어 FIFO·RR 커널에서 CPU1은 seq4의 44바이트를 게시할 때 4 KiB 페이지의 남은 4,052바이트를 지운다. 정렬용 4바이트를 지운 뒤 실제 기계어 루프가 8바이트씩 506번 실행된다. 각 회차의 저장·비교·분기만 세어도 B와 실제 게시 명령 P 사이에 최소 1,518개 명령이 있다. QEMU 6.2의 `shift=0`에서는 가상 시간 1,518 ns 이상이고, 62.5 MHz에서 **A − B는 최소 94틱**이다. 실제 여섯 부팅에서 133~252틱을 관측했다.

CPU0이 먼저 티켓을 얻으면 C는 B와 꼬리 지우기에 앞선다. CPU1이 먼저 얻으면 게시 이후 A를 읽고, 티켓 반납 전에 최소 16개 명령을 더 실행하므로 C는 A보다 적어도 한 틱 늦다. 이 경로의 계수 시계에서 P와 C가 같은 틱에 있을 수 없다. P의 개별 틱 값을 직접 읽은 기록은 없으며, 기본 MTTCG 또는 실물 CPU의 시간 하한은 이 결과에서 도출할 수 없다. 후속 관측은 동일 ELF의 CPU1 ring-tail 저장과 3→4 변경을 직접 연결하고, 시각을 주장하려면 해당 가상 카운터와 같은 시계에서 불확실성을 함께 측정해야 한다.
