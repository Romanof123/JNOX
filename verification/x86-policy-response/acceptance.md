# x86 application fault policy / 시험 합격 기준

Local follow-up to the two-app supervision fixture at `05bfea0`. Use one x86-64 QEMU PC CPU, a free-running guest HPET for timing, and periodic PIT IRQs for wakeups. Use identical kernel, wrapper, Rust and C executables in every case. Supply a third Multiboot module separately. The trusted launcher supplies Rust and C modules in their registered slot order. This fixture does not authenticate the boot bundle.

The normal, early omission, late omission, unmonitored omission, busy server and blocked server cases must all complete. Keep raw UART, process exit, artifact hashes and per-job timestamps. Keep failed trials. For every isolation verify the affected task stops, the healthy task meets its deadlines, and existing or subsequent IPC calls return the expected peer status. For a busy server, verify it actually occupied the guest CPU at interrupt entry. For a blocked server, verify both processes were IPC-blocked immediately before the kernel acted.

## Timing allocation for this experiment

Compare observed HPET times with the absolute per-job cutoff derived from its nominal release. The cutoff is inclusive. Use a **12 ms detection budget** (one nominal 10 ms PIT interval plus 2 ms of observation/dispatch allowance) and a **15 ms cutoff-to-completed-isolation budget** (another 3 ms for revocation and cleanup). These are preselected experimental acceptance limits. Also measure actual isolation minus detection and time to a waiting caller observing peer loss. A later fresh call is a distinct observation.

작업 완료 기한과 미완료 격리 시각은 같은 명목 릴리스를 기준으로 독립 설정한다. 측정값에는 기한 초과 검출, 격리 완료, 대기 중 호출자의 실제 오류 관측을 따로 남긴다. 시험 예산의 근거는 현재 PIT 간격이다. 위험별 FTTI, 액추에이터와 물리 안전 출력까지의 시간 및 제품 승인값은 실보드와 제품 안전 분석에서 별도로 결정한다.
