# Periodic jobs during an outstanding sector read / 디스크 읽기 대기 중 주기 작업

On one emulated AArch64 CPU, two separate Rust EL0 applications shared the ordinary native FIFO scheduler. The higher-priority application performed 256 deterministic calculation steps every 25 ms. The lower-priority application held the sole permission to read a sector and slept between polls for its one request. This fixture gives the periodic task a 15 ms response deadline and a 5 ms elapsed calculation budget. The control used a read-only raw disk. The delayed case used a read-only QEMU `null-co` device with 280 ms backend latency. [Guest source and build instructions](https://github.com/Romanof123/JNOX/tree/3ac9d4fc41d3967af1d2c08d7711fba6485768dd/verification/periodic-read) · [Storage requirement and TEE ticket](https://github.com/Romanof123/JNOX/issues/529)

| Cold-boot pair | Longest response, normal disk | Longest response, delayed disk | Interval throughout which the delayed read was outstanding, guest monotonic time |
| --- | ---: | ---: | ---: |
| 02 | 0.366672 ms | 0.379584 ms | 55.824976–311.040480 ms |
| 03 | 0.467824 ms | 0.407296 ms | 62.087536–318.428592 ms |
| 04 | 0.385632 ms | 0.436832 ms | 56.505904–308.612480 ms |

All 30 calculations produced the expected results and met both time bounds. All 15 delayed-disk jobs fell entirely between two pending observations of the same read, from their scheduled release to completion. The reader eventually received 512 bytes with the expected contents. The scheduler dispatched all 30 jobs from idle. Preemption of a runnable reader during an outstanding read, running the periodic task alongside the TEE ticket, and physical-device deadlines remain open. The native runtime used for this experiment is available on the pinned workload branch. [Original native disk service](https://github.com/Romanof123/JNOX/pull/480) · [Separate boot-time secure-media test](../tee-media/stall.md)

In the first pair, both applications printed diagnostic messages during the timing window. Job 2 on the normal disk took 21.834880 ms from release to finish, exceeding its deadline by 6.834880 ms. The reader had already collected its result 4.150256 ms before that release. The timer trace places the late dispatch at a reader console-write boundary. After the applications deferred their reports, the six subsequent boots above used the same kernel and application binaries across both devices. The trace does not identify how much of the original delay was spent in each component. [Original diagnostic source](https://github.com/Romanof123/JNOX/tree/e94a34a/verification/periodic-read)

## 한국어

단일 가상 CPU의 일반 FIFO 런타임에서 두 앱을 실행했다. 한 앱만 디스크 한 섹터를 읽을 권한을 가졌고, 다른 앱은 25 ms마다 계산했다. 느린 디스크를 붙인 세 번의 부팅에서는 15개 작업 모두 같은 읽기 요청이 미완료인 동안 시작하고 끝났다. 일반 디스크를 포함한 후속 여섯 부팅에서 30개 작업 모두 15 ms 마감과 5 ms 계산 예산을 지켰다. 모두 유휴 CPU에서 깨어났다. 최초 일반 디스크 시험의 6.834880 ms 마감 초과도 보관했다. 이 결과는 일반 런타임의 가상 시험에 해당한다. TEE 티켓과 안전 앱의 동시 실행, 실행 중인 읽기 앱의 선점, 실물 기한 검증은 남아 있다.

## Offline replay / 재현

The archive contains eight boots, two decoders, controller and scheduler traces, application binaries, the kernels that launched them, and five negative controls. SHA-256 `140c9331e90fae083e996abc46ac8cfac6a1c4f96d30661a6ea97f63d529e1a8`. Extract it into an empty directory, then run both commands from that directory with Python 3.10 or later. 압축을 풀고 아래 명령으로 최초 실패와 후속 결과를 재현할 수 있다. [Download the evidence / 시험 원본](evidence.zip)

```sh
python3 -B replay_packet.py
python3 -B negative.py
```
