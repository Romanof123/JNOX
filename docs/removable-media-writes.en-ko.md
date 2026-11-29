# Writable standard media / 범용 파일시스템 쓰기

CAP-007 · REQ-010/011/014 · [Three-format write acceptance #487](https://github.com/Romanof123/JNOX/issues/487) · [Read-only profiles](removable-media.en-ko.md) · [File creation and allocation #488](https://github.com/Romanof123/JNOX/issues/488)

## Existing-file updates / 기존 파일 수정

The packaged service may open one explicitly writable FAT32, exFAT or ext4 volume. Only that service owns the block device. The initial write operation changes bytes inside an existing, allocated regular file. Each request carries an absolute path, a byte offset and up to 512 bytes. It can span two physical sectors. The client receives a byte count after all requested sector writes and the device flush complete. A failed completion may leave some or all bytes on disk. Close the uncertain mount and check the file on a fresh mount before deciding how to recover.

The service must resolve and validate the entire byte range before publishing any write. Preserve the other bytes in partially covered sectors. Reject incompatible features, file or device write protection, out-of-range requests, unsupported allocation layouts and missing flush support. A read-only package continues to reject writes. The write profile currently targets in-place content updates. File size, names, allocation and timestamps are unchanged. Formatting, crash consistency of ordinary volumes, product safety assurance and partition discovery have separate requirements.

패키지가 FAT32·exFAT·ext4 중 하나와 쓰기 권한을 지정한다. 앱의 쓰기 요청이 기존 파일 범위 안에 있으면 파일 서비스를 통해 실제 데이터 섹터를 수정하고 장치 플러시 완료 뒤 결과를 돌려준다. 섹터 앞뒤의 다른 바이트와 다른 파일의 내용은 보존해야 한다. 완료 여부가 불확실하면 해당 마운트에서 계속 쓰지 않고 새 마운트에서 파일을 확인한다. 이 단계는 디스크 공간을 새로 할당하지 않는다. 파일 크기 변경·생성·이름 변경과 일반 POSIX 진입점은 #488에서 이어진다.

## Interoperability acceptance / 호환성 인수

For each format, populate a fresh standard image on the host. The guest must change data across a sector boundary in a nested regular file. Before closing the writer VM, capture the caller acknowledgment and live device write/flush counters. Open the same disk from a cold JNOX reader and an independent host reader, compare every file and run the format's read-only consistency checker. Keep the first failure and the actual tested feature flags. Document unsupported ext4 feature combinations, FAT32 short-name limits and exFAT allocation checks alongside the results.

형식별 호스트 도구로 확인한 기준 파일과 게스트의 변경값을 조합해 예상 결과를 만든다. 새 게스트와 외부 도구가 그 내용을 읽고, 변경하지 않은 파일의 모든 바이트와 파일시스템 검사 결과까지 일치해야 해당 프로필을 인수한다.
