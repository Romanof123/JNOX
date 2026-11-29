# Native write, flush and cold readback / 네이티브 쓰기·플러시·콜드 부팅 실측

On source `20d93fd10b9465b98d6bde9e9e83256fcdaae59a`, a Rust EL0 owner wrote two distinct 512-byte payloads at sectors 8 and 16 of a private 17-sector QEMU raw disk. The writer reaped both OUT requests before it submitted FLUSH. A fresh read-only VM opened the same file and returned all 1,536 requested bytes from sectors 0, 8 and 16. After each VM exited, the host compared all 8,704 bytes to the postimage it had prepared before compilation. The other 15 sectors retained their original contents. [Exact measurements and hashes](receipts.json) · [SDK, device contract and commands](../../write-flush.en-ko.md)

| Request | LBA | SDK return | Submitted / reaped | Used head / bytes / status |
| --- | ---: | ---: | --- | --- |
| OUT | 8 | 512 | 1 / 1 | 0 / 1 / 0 |
| OUT | 16 | 512 | 2 / 2 | 0 / 1 / 0 |
| FLUSH | 0 (reserved) | 0 | 3 / 3 | 0 / 1 / 0 |

The host validated these records while the writer VM was alive. Both file-backed comparisons produced SHA-256 `a223783aa05fe084c87b6eb2884f2ae94fc07cdb5004dc9772ef2ae968f7072c`. The positive profile reported negotiated FLUSH = 1. Queue field “reaped” counts entries consumed by the driver.

| Development control | Observed result |
| --- | --- |
| Writer submits LBA 17 before any valid operation | ERANGE (−34), submission index 0 before and after. |
| Writer attempts FLUSH before reaping the first OUT | EBUSY (−16), submission index 1 before and after, reaped index 0. |
| Ungranted slot, then a separate read-only owner | Both received EACCES (−13) on write, flush and mutation reap. The read-only owner observed submission index 0 before and after, and its disk matched the full preimage. |
| Write owner with read-only medium | EROFS (−30) on discovery. The disk matched the full preimage. |
| Writable medium with FLUSH unoffered | Device configured with `write-cache=off,config-wce=off`. Negotiated FLUSH was 0. Submit returned −95 with both queue counters at 0, and the disk matched the full preimage. |

The first integrated development attempt passed all five write-gate boots, all four read-only regression boots and 12 host test methods. The read-only regression read 1,536 bytes and matched its separate disk hash before and after shutdown. It also observed ENODEV for an absent device, EROFS for writable media and ENOSYS on capacity for the unselected profile. The write-gate seed was `ab481f29`, and the read-only seed was `a10479f023`. Host tests included successful guest exit codes with a missing FLUSH and receipts with an incorrect status, length or order. This run measured orderly virtual restart. Physical power loss, a device that accepts FLUSH and later reports an I/O error, timeout injection, and on-disk filesystem recovery remain separate verification cases.

허가된 Rust EL0 앱이 17섹터 디스크의 8번과 16번에 서로 다른 512바이트를 썼다. 두 OUT을 모두 회수한 뒤 별도 FLUSH를 제출해 실제 장치의 성공 상태 0을 확인했다. 호스트는 VM이 살아 있는 동안 위 세 요청의 순서·길이·상태를 검사했다. 새 읽기 전용 VM은 같은 파일의 0·8·16번에서 총 1,536바이트를 반환했다. 호스트가 미리 만든 예상 이미지와 두 VM 종료 뒤 각각 8,704바이트 전체를 대조했고, 나머지 15섹터도 일치했다.

미허가 호출자와 읽기 전용 소유자는 세 변경 연산 모두 −13, 읽기 전용 매체는 −30을 받았다. 범위 밖 쓰기는 −34, 첫 쓰기 회수 전 플러시는 −16이며 두 경우 모두 제출 인덱스가 유지됐다. FLUSH 기능을 제공하지 않는 쓰기 가능 장치에서는 협상 값 0, 제출 결과 −95와 큐 인덱스 0을 확인했다. 최초 통합 실행에서 신규 5회·기존 읽기 전용 4회의 게스트 부팅과 12개 호스트 시험을 통과했다. 전원 차단·디스크 형식 복구·실제 장치 완료 오류 및 시간 초과 주입은 이 실측 범위 밖이다.
