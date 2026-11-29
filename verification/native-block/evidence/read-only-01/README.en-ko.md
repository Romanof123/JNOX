# Native block reader on AArch64 virt / AArch64 가상 장치의 네이티브 섹터 읽기

In the #478 development run, the authorized Rust EL0 process read all 512 bytes from sectors 0, 8 and 16 of a 17-sector QEMU disk. The host independently reconstructed the three buffers from guest output and compared them to the corresponding offsets in the raw disk. All 1,536 bytes matched, and the full disk SHA-256 stayed `db38a17e096a139b27db7e5f44aa1d19ce65262d16d535af43d53c4ae78a7bd6` after shutdown. [Compact observations](receipts.json) · [SDK and rerun instructions](../../README.en-ko.md)

| Cold boot at source `cfb6f2b7c9106b67cba3e2375a7edd88ad71e738` | Observed result | Slot 0 / slot 1 exit |
| --- | --- | --- |
| Read-only disk | Capacity 17. Sector 17 returned ERANGE before submission, with the submission index 0 before and after. The three completions used head 0, device-written length 513 and status 0. | 92 / 93 |
| Device absent | The owner received ENODEV. | 92 / 94 |
| Writable raw disk copy | The owner received EROFS during negotiation. The copy's full hash stayed equal to the original. | 92 / 95 |
| Ordinary headless FIFO package, block grant omitted | Both native processes received ENOSYS from the unselected operation. | 96 / 96 |

Slot 0 ran before the owner and required EACCES on capacity, submission, reap and diagnostics. The first three boots used the same kernel. The disabled control rebuilt the package without the grant. Both the initial candidate `62abd36d79c40430f8d1c0dbeab51daa38026bf0` and the final measured source completed all four configurations on their first attempt. The final host suite passed six tests, including equal-content selected sectors, incomplete or incorrect returned data and changed disk identity. The development fixture used seed `a10479f023`. The measurements cover single-CPU QEMU virt, modern virtio-mmio and a static 512-byte-sector raw device. Fault injection for malformed used rings, timed-out I/O, persistent writes, flush and recovery are separate acceptance cases.

허가된 Rust EL0 프로세스가 17섹터 디스크의 0·8·16번 섹터에서 각각 512바이트를 읽었다. 호스트가 게스트에서 받은 1,536바이트 전체를 디스크의 해당 위치와 대조했고, 종료 뒤에도 원본 전체 SHA-256이 같았다. 용량과 같은 17번 섹터는 ERANGE였으며 요청 전후 제출 인덱스가 모두 0이었다. 실제 완료 3건은 각 513바이트와 성공 상태 0을 반환했다. 미허가 앱은 네 연산 모두 EACCES를 받았다. 장치 없음은 ENODEV, 쓰기 가능 장치는 EROFS, 블록 기능을 선택하지 않은 일반 프로필은 ENOSYS를 기록했다. 이 결과는 가상 읽기 전용 장치에 한정하며 영속 쓰기·플러시·복구는 후속 단계에서 검증한다.
