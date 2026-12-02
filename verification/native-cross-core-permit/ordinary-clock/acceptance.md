# Nonstopping observation of a cross-core permit / 두 코어 안전 허가의 연속 실행 관측

Run the archived nominal-same FIFO and RR kernels once each on the ordinary two-vCPU QEMU `virt` machine with multi-threaded TCG. Keep the original role ELFs and calendar. Record the emulator, kernels, observer and launch settings. The new run must retain the normal guest counter, 62,500,000 ticks per second. The earlier instrumented single-thread runs and the original uninstrumented multi-thread runs have independent time lines. [Original requirement](https://github.com/Romanof123/JNOX/issues/401) · [Single-thread measurement](../publication/README.en-ko.md)

1. Establish that sequence 3 enabled the output. Derive its deadline D from its accepted issue plus 1,250,000 ticks. Read the opening expiry decision C from the protected receiver record and corroborate it with the actual counter instruction when available.
2. Identify the CPU1 release store from the frozen ELF. Correlate the observed change of the physical queue tail from 3 to 4 with handle 16, length 44 and the valid sequence-4 frame. Any missing evidence limits the result to what the observer can actually identify.
3. Bracket the store P using ordered observations of the same QEMU virtual clock before and after it. Convert both endpoints to architectural ticks by integer division by 16. Report the entire interval. Equality requires both endpoints to equal C and D. If D lies inside a wider interval, its membership alone cannot decide equality.
4. Check the opening queue state, expired sequence, output fall, final inhibit, and any protected commit for the successor. Retain inconclusive runs and diagnostic perturbations. The ordinary-clock result applies to the recorded runs.

기준 ELF와 기존 일정을 그대로 사용한다. 게시 명령 전후를 같은 가상 시계에서 관측하고 양 끝을 모두 보관한다. 양 끝이 모두 실제 만료 판정과 기한의 같은 틱이어야 정각 조건을 충족한다. 계측 부팅의 시각을 다른 부팅에 적용할 수 없다.
