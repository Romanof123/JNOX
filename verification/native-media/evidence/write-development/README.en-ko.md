# Native external-media updates · 개발 검증 기록

Issue #487, developer verification on AArch64 QEMU, source `1b47d889bd028244a11ae9460a82687c21779a55`. The 19 Rust model tests, three host oracle tests and 18 serial guest boots passed. [Per-format hashes, byte counts and QMP counters](receipts.json)

The public checkout `5dd5290e8b7980ba2b99ec78289dcfba07a971bf` has the same complete Git tree, `267de722230caa36b98f35f09bffabf163f42fe3`, as the measured development checkout. 공개 커밋에서 같은 소스 트리를 체크아웃해 세 형식의 시험을 재현할 수 있다. [Public source](https://github.com/Romanof123/JNOX/tree/5dd5290e8b7980ba2b99ec78289dcfba07a971bf) · [Reproduction commands](../../../../docs/removable-media-writes.en-ko.md)

| 64 MiB volume | Normal update, physical writes / successful flushes | No FLUSH feature, writes / flushes | Injected flush error, writes / failed flushes | Fresh read-only run, clean / damaged |
| --- | --- | --- | --- | --- |
| FAT32 | 2 / 1 | 0 / 0 | 2 / 1 | Pass / pass |
| exFAT | 2 / 1 | 0 / 0 | 2 / 1 | Pass / pass |
| ext4 (`extent,filetype`) | 2 / 1 | 0 / 0 | 2 / 1 | Pass / pass |

Each ordinary client overwrote 43 bytes at offset 509 of the existing `/media/DOCS/HELLO.BIN` through IPC. A direct block call returned `EACCES`. A write to a missing file returned `ENOENT` and a write past the end returned `EFBIG`. The writer acknowledged 43 bytes and returned the same 43 on immediate readback. Each full image matched the host's independently constructed byte-for-byte postimage. Each fresh guest read all 8,579 bytes of the updated nested file and 43 bytes of `/media/ROOT.BIN`. Host tools extracted both files and the empty file and passed `fsck.fat`, `fsck.exfat` or `e2fsck` after the write. The clean and damaged read-only runs reused the #485 reader profile on separately seeded images. All six preserved their complete images.

When the device omitted FLUSH, the request returned `ENOTSUP` and left the image unchanged. When the backend rejected the flush after two successful sector writes, the request returned `EIO`. The service quarantined that mount, and the next read and write returned `EIO`. On this backend the new bytes were observable in the disk image after the error. A caller receiving `EIO` cannot infer which bytes are durable. These measurements cover in-place overwrites in the selected format subsets. Create, delete, resize and persistence through a physical power cut require separate evidence.

## 한국어

세 형식마다 정상 쓰기, 콜드 재부팅 읽기, FLUSH 기능 없는 장치, FLUSH 오류 주입을 검증했다. 별도 이미지로 기존 읽기 전용 정상·손상 시험까지 형식당 6회, 총 18회 부팅했다. 실제 기기 전원 차단 시험은 별도다.

앱이 IPC로 기존 파일의 509번째 바이트(0 기준)부터 43바이트를 바꾸자 512바이트 섹터 두 개에 쓰고 FLUSH 한 번이 성공했다. 호스트가 독립적으로 계산한 전체 64 MiB 예상 이미지와 결과가 일치했다. 재부팅한 JNOX 앱과 외부 도구가 변경된 파일 8,579바이트, 루트 파일 43바이트, 빈 파일을 확인했다. 외부 파일시스템 검사기도 세 형식 모두 통과했다. 앱의 직접 블록 접근, 없는 파일 쓰기, 기존 파일 크기를 넘는 쓰기는 각각 거절했다.

FLUSH 기능이 빠진 경우 `ENOTSUP`가 발생했고 쓰기 횟수는 0이었다. FLUSH 오류를 주입하면 갱신 요청이 `EIO`로 종료되고 해당 마운트의 후속 읽기·쓰기에도 `EIO`가 반환됐다. 이 경우 실제 저장된 내용은 장치에 따라 달라질 수 있다. 시험 범위는 기존 파일 내부 덮어쓰기다. 파일 생성·삭제·크기 변경 및 실물 전원 차단 내구성에는 별도의 구현과 검증이 필요하다.
