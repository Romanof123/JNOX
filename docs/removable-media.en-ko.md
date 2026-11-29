# Read-only FAT32, exFAT and ext4 media / 범용 파일시스템 읽기 마운트

CAP-007 · REQ-010/011/014 · [Media interoperability #485](https://github.com/Romanof123/JNOX/issues/485) · [Filesystem plan](filesystem-plan.en.md) · [한국어 계획](filesystem-plan.md)

For DOS disks with a fixed root directory, see the [FAT12 and FAT16 profile / DOS FAT12·FAT16 개발 가이드](dos-fat-media.en-ko.md).

## Package contract / 패키지 계약

The native safety volume serves configuration files under `/safe`. The removable-media service reads an external volume under `/media`. The package chooses one filesystem and one read-only disk for the media service. This reference uses a volume starting at sector zero on a disposable AArch64 virt device with 512-byte sectors. A native app requests a file by pathname and offset over IPC. Only the service has the raw block grant. The service must reject writes, missing names, traversal, unsupported features and invalid disk references before returning unverified bytes. No mount operation repairs or formats media.

파일 형식은 패키지가 선택한다. 일반 앱은 `/media` 아래 경로와 오프셋으로 읽기를 요청하고 실제 디스크는 파일 서비스만 접근한다. 최초 프로필은 볼륨이 0번 섹터에서 시작하는 읽기 전용 가상 디스크다. 파티션 선택, 쓰기 및 파일시스템 복구는 후속 범위다. JNOX 자체 안전 파일 형식은 독립적으로 유지한다. [Native safety volume](safety-volume-reference.en-ko.md)

| Format | First interoperability target |
| --- | --- |
| FAT32 | A clean 512-byte-sector volume, regular files and subdirectories, ASCII short names, and data chains using the selected FAT. Verify a volume made with a FAT32 formatter. [dosfstools](https://github.com/dosfstools/dosfstools) |
| exFAT | A clean single-FAT volume with 512-byte sectors, supported names, checked directory entry sets, allocation information and bounded file reads. Verify stock-formatted media with host-side tools. [Microsoft on-disk specification](https://learn.microsoft.com/en-us/windows/win32/fileio/exfat-specification) |
| ext4 | A clean extent-based volume with regular files and linear directories. Freeze the formatter's feature flags in the fixture. Feature sets requiring unsupported metadata interpretation or journal replay have their own qualification. [Linux ext4 disk structures](https://www.kernel.org/doc/html/latest/filesystems/ext4/index.html) |

## Acceptance / 인수

Record the formatter, population and independent host readback for each format. The app reads a nested binary file with multiple requests, reads an empty file and probes EOF, a missing path, traversal, a write request and unauthorized raw access. Compare all returned bytes against the independently supplied input and compare the disk digest before and after unmounting. A second reviewer chooses new payloads, checks the supported subsets and identifies any untested failures. Publish exact source, commands, first failed trials and an English/Korean verdict.

형식별 표준 도구로 만든 이미지에 빈 파일과 여러 섹터에 걸친 이진 파일을 넣는다. 다른 검증자가 준비한 바이트와 게스트 반환값을 대조하고 시험 뒤 디스크 전체 해시를 비교한다. 포맷 지원 여부와 지원하는 기능 범위, 외부 도구가 다시 읽은 결과를 각각 기록한다. 읽기 인수로 쓰기·충돌 복구 또는 제품 기능안전 승인을 주장하지 않는다.

## Read a file / 파일 읽기

Enable the `media-fs` feature of `jnox-native`. Configure the package with a client in slot 0, the media service in slot 1, `--ipc-route 0:1` and `--block-read-owner 1`. The service argument selects `fat32`, `exfat` or `ext4`. The caller gives the absolute monotonic deadline and offset to a service client. Each call reads up to 512 bytes and returns the file length and actual byte count. Advance by the returned count until it reaches zero. A failed read leaves the caller's buffer intact. [SDK](../sdk/native-aarch64/rust/src/media_fs.rs) · [Guest example](../examples/native-media-fs/src/main.rs)

```rust
use jnox_native::media_fs::Client;

fn read_chunk(deadline_ns: u64, offset: u64, buf: &mut [u8; 512])
    -> Result<(u64, usize), i64>
{
    Client::new(1, deadline_ns).read_at(b"/media/DOCS/HELLO.BIN", offset, buf)
}
```

Use one volume at sector zero. FAT32 lookup in this profile uses ASCII short names or the file's 8.3 alias. The exFAT profile requires a clean single-FAT volume and ASCII names in directories traversed by the reader. The ext4 profile uses ordinary initialized extents and a limited feature set. The fixture was created with `mke2fs -t ext4 -O none,extent,filetype`. Volumes with the usual distribution defaults such as a journal, 64-bit group descriptors and metadata checksums are outside this reader's accepted feature set. File size is limited to 64 MiB, path length to 63 bytes and nesting to four components under `/media`. [Image preparation](../verification/native-media/fixtures.py) · [Build and QEMU gate](../verification/native-media/verify.py)

앱은 반환된 바이트 수만큼 오프셋을 전진시켜 파일을 읽는다. 읽기 프로필의 FAT32는 8.3 이름, exFAT는 지정한 ASCII 경로를 지원한다. ext4는 지정한 기능 조합으로 만든 깨끗한 볼륨에서 사용한다. 일반 리눅스 기본값으로 만든 ext4 디스크의 저널·64비트·메타데이터 체크섬은 이 프로필의 지원 범위 밖이다.
