# Periodic EL0 jobs during a native disk read / 디스크 읽기 중 주기 작업

This two-process, one-vCPU QEMU virt test uses the ordinary native FIFO scheduler and the read-only block service from [PR #480](https://github.com/Romanof123/JNOX/pull/480), revision `f318549d510aa7203ec55e220260c61bbd64c184`. Main at `4c39737bc681adef5b560a9a53fb226405742cfe` contains the boot-time TEE storage case. The native block service exercised here comes from the PR revision.

Slot 0 is a periodic safety-workload surrogate with priority 7. It starts a fixed calendar, sleeps until five absolute releases at 25 ms intervals, and updates a deterministic 32-bit state using 256 sample steps per release. Each job has a 15 ms response deadline from release and a 5 ms elapsed work budget from the first timestamp after waking to the timestamp after the update. The task buffers its five samples before printing. The reader defers its console output until at least 250 ms after submission. The host recomputes every output and checks both time bounds even if the process eventually exits successfully. The clock is guest `CLOCK_MONOTONIC`.

Slot 1 has priority 6 and the package's sole block-read grant. It submits one sector-1 request, samples the guest clock before attempting to collect the result, records another sample after each `EAGAIN`, and sleeps 30 ms between attempts. The ordinary control reads a known sector from a read-only raw disk. The slow case uses one attached read-only QEMU `null-co` device with a uniform 280 ms backend delay and zero-filled reads. Both must complete the same controller request normally, return exactly 512 bytes of the expected contents, and retire both EL0 processes. Per-sector contents are checked by their FNV-1a checksum.

The slow case admits a job only if its release and finish fall between the sample **after** the first pending result and the sample **before** the last pending result. With a single submission, that interval conservatively proves the read was still outstanding. Kernel records must show the periodic slot sleeping five times and dispatching saved frames. Intermediate waits may leave the CPU idle. Results describe this finite ordinary native workload on QEMU. TEE service scheduling, physical-device timing, ASIL certification and whole-system real-time guarantees require separate evidence.

단일 가상 CPU에서 별도 EL0 프로세스 두 개를 실행한다. 슬롯 0은 25 ms 간격으로 다섯 번 깨어나 계산하고, 호스트가 각 결과·15 ms 응답 기한·5 ms 작업 예산을 확인한다. 슬롯 1만 실제 읽기 전용 장치에 접근한다. 느린 장치에서는 첫 번째 미완료 응답 직후부터 마지막 미완료 응답 직전까지를 경계로 삼아 각 작업의 예정 시각과 완료 시각이 모두 그 안에 있는지 검사한다. 슬롯 1이 읽기 결과를 기다리며 절대 시간 수면에 들어가므로 두 슬롯이 동시에 대기하면 CPU가 유휴 상태가 될 수 있다. 이 결과의 범위는 QEMU의 일반 EL0 런타임이다.

Run from the complete checkout using a new output directory and the shared lab lock. The runner preserves the package manifest, both user ELFs, kernel, launch arguments, controller events, UART and per-job timings. Replay reads the capture without booting another guest.

```sh
flock "$JNOX_LAB_ROOT/run.lock" python3 verification/periodic-read/run.py --out "$NEW_OUT"
python3 verification/periodic-read/run.py --replay "$NEW_OUT"
```
