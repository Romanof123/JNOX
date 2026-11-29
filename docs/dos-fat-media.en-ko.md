# DOS FAT12 and FAT16 media / DOS FAT12·FAT16 매체

CAP-007 · REQ-010/011/014 · [Acceptance #492](https://github.com/Romanof123/JNOX/issues/492) · [Common overwrite contract](removable-media-writes.en-ko.md)

The package selects `fat12` or `fat16` at sector zero on a 512-byte-sector disk. A client addresses a regular file by an ASCII short pathname under `/media`. The file service owns the block grant. The reference operations are read and flush-acknowledged overwrite within the current file length. Use `rw-fat12` or `rw-fat16` for a writable service. A protected file on a writable volume must reject a write before changing a sector. Creation, allocation and resizing remain in [#488](https://github.com/Romanof123/JNOX/issues/488).

Select the format by data-cluster count derived from the BIOS parameter block. Reject type mismatches, inconsistent geometry, volumes longer than the device and FATs too short for that cluster count. Read the root directory from its fixed table and limit traversal to its declared entry count. Subdirectories use checked cluster chains. Decode FAT12 odd and even packed entries including entries crossing a sector, and FAT16 little-endian entries. Check reserved entries and mirrored FAT values where visited. Reject free, bad, reserved, out-of-range and cyclic links in a live chain. Apply the existing bounded ownership and failure checks before writing.

Verify a real standard-formatted image of each type. Exercise root, nested and empty files, EOF, a protected file, an update crossing a sector boundary, a subsequent cold read, and malformed media. Compare the full disk before and after using external tools. Cover the FAT12 packed-entry boundary explicitly. Record the exact virtual profile and distinguish the host tests and guest results.

패키지에서 형식과 쓰기 권한을 정한다. 앱은 8.3 경로로 파일 서비스에 요청한다. BPB로 계산한 데이터 클러스터 수와 요청한 형식이 일치해야 한다. 고정 루트 디렉터리와 체인형 하위 디렉터리를 구분하고 FAT12의 섹터 경계에 걸친 항목도 해석한다. 기존 파일 범위만 수정하며 플러시 뒤에 성공을 반환한다. 두 형식 각각에서 표준 도구로 만든 디스크를 부팅해 권한·손상 거부·콜드 읽기와 이웃 바이트 보존을 독립적으로 확인한다.

## Native app and guest trials / 앱과 게스트 시험

The reference service accepts one or two FAT copies and a power-of-two cluster size of 1–64 sectors. A path may contain up to four components and 63 bytes including `/media/`. A request transfers up to 512 bytes. The FAT walker visits at most 4,096 clusters per chain. Write ownership checks cover up to 32 directories including the root and share the service's limit of 8,192 sector reads per request. A volume with no usable BIOS parameter block, or a partitioned whole disk whose volume starts past sector zero, requires a different profile.

이 프로필은 512바이트 섹터와 FAT 사본 1~2개를 사용한다. 한 요청은 최대 512바이트이며, 한 체인은 최대 4,096개 클러스터까지 검사한다. 쓰기 전에 할당 소유권을 확인할 수 있는 범위는 루트 포함 디렉터리 32개, 요청당 섹터 읽기 8,192회다. BPB가 없는 초기 DOS 매체와 MBR/GPT 파티션 선택은 별도 범위다.

Enable the `media-fs` feature of the Rust SDK. Place the example app in slot 0, the file service in slot 1 and grant IPC route `0:1`. Give slot 1 the block write grant for an update, or the block read grant for a read-only profile. The deadline is absolute monotonic time in nanoseconds. Both formats use the same path and SDK operations. [SDK](../sdk/native-aarch64/rust/src/media_fs.rs) · [Service](../services/media-fs/src/main.rs)

```rust
use jnox_native::media_fs::Client;

fn overwrite(deadline_ns: u64, data: &[u8; 43]) -> Result<usize, i64> {
    Client::new(1, deadline_ns).write_at(b"/media/DOCS/HELLO.BIN", 509, data)
}
```

Run these commands from the source root with the [standard media toolchain](removable-media-writes.en-ko.md). Each invocation creates its own trial images. Use the format name as the service argument for reading and prefix it with `rw-` for writing. 슬롯 1에만 블록 권한을 주고 앱은 IPC로 접근한다. 아래 명령은 형식별로 새 시험 디스크를 만들고, 앱이 파일 내용을 바꾼 뒤 같은 디스크를 새 게스트에서 확인한다.

```sh
run=$(mktemp -d)
for fmt in fat12 fat16; do
    python3 verification/native-media/verify.py "$run/read-$fmt" --format "$fmt"
    python3 verification/native-media/verify_writes.py "$run/write-$fmt" --format "$fmt"
done
```

## Verification record / 검증 기록

The development campaign booted FAT12, FAT16 and the existing FAT32 profile six times each. An independent verifier booted FAT12 and FAT16 five times each with different fragmented files. The verifier compared the complete cold-read data and the full disk against the expected byte-level change, then checked each volume with external FAT tools. Both runs used AArch64 QEMU virt. Physical storage and power-loss recovery have separate acceptance in [#459](https://github.com/Romanof123/JNOX/issues/459).

개발 시험은 FAT32 회귀를 포함해 18회 부팅했다. 별도의 검증자가 두 DOS 형식에서 총 10회 부팅해 보호된 파일의 쓰기 거부, 클러스터 체인의 순환, FAT 사본 불일치 및 재부팅 뒤 파일 내용을 확인했다. 앱이 지정한 영역만 바뀌었는지 디스크 전체를 대조했다. [Developer run / 개발 결과](../verification/native-media/evidence/dos-development/README.en-ko.md) · [Independent run / 독립 결과](../verification/native-media/evidence/dos-independent/README.en-ko.md)
