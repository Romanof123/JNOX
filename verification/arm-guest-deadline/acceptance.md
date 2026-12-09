# CAP-017 single-CPU contention test · #497

The virtual acceptance criterion is a periodic JNOX EL0 control job every 20 ms with an inclusive 10 ms deadline from nominal release to receipt of its result in EL2. These are bench values. Schedule the first release 100 ms after the Linux PID 1 marker on a single Cortex-A72 vCPU under normal QEMU TCG. Re-arm absolute CNTHP deadlines independently of Linux's virtual timer. Use the standard JNOX periodic scheduler and sample the physical counter in the EL0 job and on return. Buffer observations in EL2 until the run ends.

- One sleeping Linux reference and three independent busy boots must each produce 50 valid sequential generations on their original phase. No recorded completion may miss its deadline. A skipped release, missing result, bad output or stalled VM fails.
- Use the same Linux Image and control binary for both workloads. The busy PID 1 has no yield, blocking call or idle instruction inside its loop. At least 90% of physical timer preemptions must directly sample the two-instruction userspace loop. Check strictly increasing loop counters. Linux can service its own interrupts between observations.
- In an additional busy boot, extend job five with a 14 ms wait measured in the application. Require the kernel scheduler and the independent counter calculation to agree on exactly one miss and halt the test. Reject late reports marked on time.
- Scope is single-vCPU temporal interference with this fixed workload. The test ends by retaining the CPU in EL2. Guest restart, arbitrary guest faults, a stuck control application, direct device assignment, hardware worst-case bounds and product safety approval remain separate tests.

단일 가상 CPU에서 Linux의 연속 계산과 JNOX EL0 제어 작업이 실행 시간을 공유한다. 20ms 주기와 10ms 기한은 이번 가상 시험용이다. 시간은 예정 릴리스부터 EL2가 완료 신호를 받은 시점까지 잰다. 다섯 번째 작업을 14ms 지연시키는 대조 시험에서는 기한 위반 한 건을 검출해야 한다.
