# Independent block read on a 113-sector image / 독립 113섹터 디스크 검증

The fresh verifier rebuilt source `cfb6f2b7c9106b67cba3e2375a7edd88ad71e738` in a clean checkout under the shared serial lock. QEMU 6.2.0 ran a single Cortex-A72 on the virt board. A separate verifier compared the UART output against the expected capacity, every returned byte, every completion field and both process exits. The original disk, read-only backing file and writable control copy matched byte for byte after all QEMU processes stopped. [Measurements and complete guest bytes](measurements.json) · [Build and run guide](../../README.en-ko.md) · [Acceptance issue](https://github.com/Romanof123/JNOX/issues/478)

| Observation / 관측 | Result / 결과 |
| --- | --- |
| Geometry and reads / 용량과 읽기 | 113 × 512 B. LBAs 0, 56 and 112 yielded 1,536 matching bytes. |
| Device completion / 장치 완료 | Submitted/completed counts advanced together from 1 to 3. Each used ID was 0, used length 513, device status 0. |
| First invalid LBA / 첫 범위 밖 요청 | LBA 113 returned ERANGE (−34). Submission count stayed at 0. |
| Ungranted caller / 미허가 호출자 | PID 0 exited 92, which requires EACCES (−13) on capacity, submission, reap and the submitted-count query. |
| Absent and unsuitable / 장치 없음 및 부적합 | Owner observed ENODEV (−19) without a device and EROFS (−30) on the writable copy. |
| Disabled profile / 기능 미선택 | Two callers each received ENOSYS (−38) on capacity and exited 96. |
| Existing headless workload / 기존 헤드리스 작업 | Independently rebuilt the existing `native-argv-rust` sensor, cooperative package with no block grant or device. Sum over [240, 256) with label `east sensor` reached its success exit 43. |

Recreate sector `i` with Python's `hashlib.shake_256(b"CAP-007 independent verifier 2026-11-29 v1\x00" + i.to_bytes(8, "big")).digest(512)` for indices 0 through 112 inclusive. Concatenate the sectors in order. SHA-256 of the 57,856-byte image was `7753b768c51283751c20478ed8ecbe74e03c1753686312d810af89809b873de3` before launch and after shutdown. The JSON evidence has SHA-256 `0d6ca11759b736db50e151819416cf98e7cc6cb9a7caa7343a988df4af4544d2` using repository LF bytes.

The four block boots passed on the first run. All six host fixture tests passed. The first legacy sensor capture timed out because the multi-process observer required a PID in its terminal record. Its UART already contained the single-process success line `NATIVE EL0 EXIT 43`. A repeat boot of the same kernel with a single-process observer confirmed the line. The disabled probe covers the capacity operation. Hardware storage, writes, flush and power-loss recovery require separate qualification.

독립 검증자가 새 체크아웃에서 직렬로 빌드하고 직접 만든 디스크를 사용했다. UART에서 얻은 0·56·112번 섹터의 1,536바이트 전체와 장치 완료 기록이 예상값과 일치했다. 종료 후 입력 원본과 두 실험용 사본 모두 57,856바이트 전체가 원본과 같았다. 범위 밖 요청을 거절할 때 제출 수는 0을 유지했고, 미허가 프로세스는 네 연산에서 EACCES를 확인했다. 기능 미선택 대조군은 두 프로세스에서 용량 조회의 ENOSYS를 확인했다. 별도로 기존 Rust 센서의 일반 헤드리스 실행도 종료 코드 43을 기록했다. 첫 센서 실행은 관찰기가 단일 프로세스 종료 행에 PID를 기대해 시간 초과했으며, 동일 커널을 재부팅하고 단일 프로세스 형식으로 판독해 확인했다. 실물 매체와 영속 쓰기·플러시·전원 차단 복구는 후속 검증 범위다.
