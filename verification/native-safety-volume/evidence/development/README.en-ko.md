# Development measurements / 개발 통합 측정

[CAP-007 issue #483](https://github.com/Romanof123/JNOX/issues/483) · [Named file SDK and design](../../../../docs/safety-volume-reference.en-ko.md) · [Guest runner](../../verify.py) · [Per-boot observations](receipts.json)

Source `5b2646a5760fe02197c2c314c268eca5ab2cd81b` passed 15 sequential AArch64 QEMU virt boots. The private 17-sector fixture contained a 73-byte generation 1 file. A separate native Rust client requested `/safe/config` from the resident EL0 file service over the package’s sole IPC route. Every client observed EACCES for direct block access. The host compared the complete 8,704-byte disk after every VM stopped and compared the full named-file readback in each cold reader. The results record the measured kernel, app, service and UART SHA-256 values, client output and QMP block-device counters. Reproduce the default payloads with `--seed 37ad11f09b`.

| Guest trials | Observation |
| --- | --- |
| Replace and cold-read in both bank directions | Two writes and two successful flushes before each client acknowledgment. On a new VM the named file contained all 137 replacement bytes, first at generation 2 and in the opposite-bank trial at generation 3. |
| Stop after data flush, before commit publication | The diagnostic service parked after one write and one successful flush. The host sent SIGKILL to that QEMU process. A fresh reader on the same backing file returned all 73 original bytes at generation 1. |
| Real device failure on first flush | QEMU blkdebug injected EIO. One write, one failed flush, zero successful flushes. The client saw EIO on replace and again on read using the same service. Remount recovered generation 1. |
| Real device failure on second flush | Two writes, one successful flush and one failed flush. The client saw EIO and the service rejected the subsequent read. A new mount observed the complete generation 2. The failed replace received no successful acknowledgment. |
| Read-only caller and missing flush support | EACCES and EOPNOTSUPP respectively. QMP reported zero writes and flushes on both disks. |
| Constructed torn commit sector, corrupt active bank, unprovisioned medium | Each native read returned EBADMSG, the caller’s buffer kept its sentinel value and the disk remained byte-identical. The corruption fixtures were prepared offline. |

The first integrated trial at `d256ffe1a4c0597d9cf9ad8f5b12a7421093acf8` observed a real generation 2 acknowledgment and all 137 successor bytes on the cold reader. The observer timed out waiting for the kernel’s all-process exit report while the file service remained resident. Commits `af972a6` and `5b2646a` added a workload-completion marker and updated its observer. The corrected `SAFE COMPLETE 120` line records the client finishing its checks before returning from `main`. The host terminates the test VM when it observes the designated marker. The first observer failure and both initial kernel hashes are retained in the measurements.

가상 단일 코어에서 안전 파일 서비스와 별도 Rust 앱을 실행했다. 성공 응답을 받은 뒤 새 VM이 `/safe/config`를 열어 교체 데이터 137바이트 전부를 읽었다. 비활성 뱅크의 첫 플러시 직후에 VM을 강제 종료한 시험에서는 이전 파일 73바이트를 그대로 읽었다. 장치의 실제 첫 번째·두 번째 플러시에 각각 EIO를 주입했을 때 교체 성공 응답이 없었고 같은 서비스의 후속 읽기도 오류가 됐다. 두 번째 플러시가 실패한 디스크를 새로 마운트하자 완전한 새 세대가 읽혔다. 앱이 성공 응답을 받지 못한 변경은 재마운트 결과로 확인해야 한다.

첫 실행에서 저장과 읽기가 끝난 뒤 관찰기가 상주 서비스의 종료까지 기다려 시간 초과했다. 앱의 작업 완료 표식으로 판정하도록 고친 뒤 15회 시험을 통과했다. 모델 강제 종료와 호스트에서 만든 손상 섹터의 결과를 각각 기록했다. 실물 전원 차단, 제품의 복구 마감시간과 안전성 승인은 후속 인수 항목이다.
