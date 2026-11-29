# Native media reader development measurements / 범용 매체 읽기 개발 측정

On source `4e27561f8edabc3fc18d4b169abf4e44e3193a7f`, the first integrated six-boot run passed on single-core Cortex-A72 QEMU virt 6.2.0. The ordinary Rust client and EL0 file service had distinct executables. The package gave only service slot 1 the read-only block grant. Each externally formatted, checked image contained 67,108,864 bytes. [Issue #485](https://github.com/Romanof123/JNOX/issues/485) · [Per-boot measurements and exact tool profiles](receipts.json) · [Runner](../../verify.py)

The recorded local measurement commit and public reproduction commit `eca714c0fd93471544ab99168abc295152cc51ce` both reference Git tree `34f543ff297ebbe9647fbc8bb7daf55fe0f3b8d4`. 공개 커밋에서 개발 측정과 동일한 소스 트리를 재현할 수 있다. [Public source commit](https://github.com/Romanof123/JNOX/commit/eca714c0fd93471544ab99168abc295152cc51ce)

| Format | Independent host utilities | Reads on valid media | Reads after damaged metadata |
| --- | --- | ---: | ---: |
| FAT32 | mkfs.fat, mtools, fsck.fat | 822 | 1 |
| exFAT | mkfs.exfat, FATtools 1.1.23, fsck.exfat | 190 | 12 |
| ext4 | mke2fs, debugfs, e2fsck | 405 | 1 |

The host formatted each disk, wrote the source file using the selected host implementation, checked the filesystem and extracted the files. Each positive guest read all 8,579 bytes of `/media/DOCS/HELLO.BIN` and 43 bytes of `/media/ROOT.BIN` over IPC. Reads of `/media/EMPTY.BIN` and beyond EOF returned zero bytes. The host compared all UART payload bytes with its independently extracted files. Negative cases covered raw block access by the client (EACCES), write attempts on the read-only service (EROFS), a missing name (ENOENT) and traversal (EINVAL). The three damaged-media guests returned EBADMSG and preserved the caller's sentinel buffer. All six trial image hashes remained unchanged. QMP recorded zero writes and flushes.

Seed `21495aef33` produced nested payload SHA-256 `af6defc5bf213dfd80052bab9f7863b56e5e964d4e9b58440261d2941d87d97d` and root payload SHA-256 `4b395b79d638b49442449be579af6b97539832a32baf34b08f19081779e3ef3c`. Client ELF SHA-256 was `7e6854dbbd19232ab35da9f802785ce561935990635b5ff494e580acddbf83fe`. Broker ELF SHA-256 was `a30d9cedcad929535673cbb15b807299defeca5443584cfc70e58c7cbcf13482`. Eleven host-model tests also passed, including FAT chain validation, exFAT allocation and ext4 sparse or unwritten extents. The first host-only exFAT setup used a FUSE option unavailable to this unprivileged test user. The final gate populates and independently reopens regular disk image files using FATtools.

Rust 앱과 파일 서비스를 분리한 AArch64 게스트 6회를 실행했다. 정상 세 형식에서 중첩 파일 8,579바이트와 루트 파일 43바이트 전체를 호스트에서 추출한 원본과 대조했다. 빈 파일과 EOF에서는 0바이트를 반환했다. 원시 장치 권한, 쓰기 권한, 잘못된 경로와 손상된 매체의 오류를 확인했다. 6회 모두 디스크 전체 해시가 유지됐고 장치 쓰기·플러시 수는 0이었다. FAT32는 짧은 이름, exFAT는 선택한 ASCII 프로필, ext4는 깨끗한 제한 기능 집합을 시험했다. 실물 장치, 파일시스템 쓰기, 전원 차단 복구는 별도 인수 범위다.
