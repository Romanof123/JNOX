# Writable standard media / 범용 파일시스템 쓰기

CAP-007 · REQ-010/011/014 · [Three-format write acceptance #487](https://github.com/Romanof123/JNOX/issues/487) · [Read-only profiles](removable-media.en-ko.md) · [File creation and allocation #488](https://github.com/Romanof123/JNOX/issues/488)

For native DOS-media updates on FAT12 and FAT16, see the [package, app and trial instructions / DOS 매체 쓰기와 시험](dos-fat-media.en-ko.md).

## Existing-file updates / 기존 파일 수정

The packaged service may open one explicitly writable FAT32, exFAT or ext4 volume. Only that service owns the block device. The initial write operation changes bytes inside an existing, allocated regular file. Each request carries an absolute path, a byte offset and up to 512 bytes. It can span two physical sectors. The client receives a byte count after all requested sector writes and the device flush complete. A failed completion may leave some or all bytes on disk. Close the uncertain mount and check the file on a fresh mount before deciding how to recover.

The service must resolve and validate the entire byte range before publishing any write. Preserve the other bytes in partially covered sectors. Reject incompatible features, file or device write protection, out-of-range requests, unsupported allocation layouts and missing flush support. A read-only package continues to reject writes. The write profile currently targets in-place content updates. File size, names, allocation and timestamps are unchanged. Formatting, crash consistency of ordinary volumes, product safety assurance and partition discovery have separate requirements.

패키지가 FAT32·exFAT·ext4 중 하나와 쓰기 권한을 지정한다. 앱의 쓰기 요청이 기존 파일 범위 안에 있으면 파일 서비스를 통해 실제 데이터 섹터를 수정하고 장치 플러시 완료 뒤 결과를 돌려준다. 섹터 앞뒤의 다른 바이트와 다른 파일의 내용은 보존해야 한다. 완료 여부가 불확실하면 해당 마운트에서 계속 쓰지 않고 새 마운트에서 파일을 확인한다. 이 단계는 디스크 공간을 새로 할당하지 않는다. 파일 크기 변경·생성·이름 변경과 일반 POSIX 진입점은 #488에서 이어진다.

## Interoperability acceptance / 호환성 인수

For each format, populate a fresh standard image on the host. The guest must change data across a sector boundary in a nested regular file. Before closing the writer VM, capture the caller acknowledgment and live device write/flush counters. Open the same disk from a cold JNOX reader and an independent host reader, compare every file and run the format's read-only consistency checker. Keep the first failure and the actual tested feature flags. Document unsupported ext4 feature combinations, FAT32 short-name limits and exFAT allocation checks alongside the results.

형식별 호스트 도구로 확인한 기준 파일과 게스트의 변경값을 조합해 예상 결과를 만든다. 새 게스트와 외부 도구가 그 내용을 읽고, 변경하지 않은 파일의 모든 바이트와 파일시스템 검사 결과까지 일치해야 해당 프로필을 인수한다.

## Write from a Rust app / Rust 앱에서 쓰기

Enable the `media-fs` feature of `jnox-native`. Package the app in slot 0 and `services/media-fs` in slot 1 with `--ipc-route 0:1 --block-write-owner 1`. Set the service argument to `--peer-arg rw-fat32`, `rw-exfat` or `rw-ext4`. The service consumes the raw grant. The app sends the path, offset and bytes over IPC. Its deadline is absolute and uses monotonic nanoseconds. [SDK implementation](../sdk/native-aarch64/rust/src/media_fs.rs) · [Working guest client](../examples/native-media-fs/src/main.rs) · [Package configuration](../verification/native-media/verify_writes.py)

```rust
use jnox_native::media_fs::Client;

fn overwrite_record(deadline_ns: u64, record: &[u8; 43]) -> Result<usize, i64> {
    let mut files = Client::new(1, deadline_ns);
    files.write_at(b"/media/DOCS/HELLO.BIN", 509, record)
}
```

이 예시는 슬롯 0의 앱이 슬롯 1의 파일 서비스에 기존 파일의 오프셋 509부터 43바이트를 쓰도록 요청한다. 파일은 미리 생성되어 있어야 하며 해당 범위에 저장 공간이 할당돼 있어야 한다. 성공 시 `Ok(43)`을 반환한다. 읽기 전용 서비스에 같은 요청을 보내면 `EROFS`, 장치가 FLUSH를 지원하지 않으면 `ENOTSUP`다. 쓰기 또는 FLUSH 시도 뒤 `EIO`가 발생하면 해당 마운트의 후속 접근도 차단되므로 새 마운트에서 내용을 확인한다. 앱이 지정하는 `deadline_ns`는 단조 시계 기준 절대 시각(나노초)이다.

## Reproduce the developer run / 개발 검증 재현

Use a fresh Linux checkout and output directory. The host needs Rust with the `aarch64-unknown-none-softfloat` target, Clang/LLVM, Python 3, `qemu-system-aarch64`, dosfstools, mtools, exfatprogs, e2fsprogs, and the Python package `FATtools` 1.1.23. Run the steps in sequence. On a shared build host acquire the project’s existing test lock first. [Tested public source](https://github.com/Romanof123/JNOX/tree/5dd5290e8b7980ba2b99ec78289dcfba07a971bf)

```sh
git clone https://github.com/Romanof123/JNOX.git jnox-media-487
cd jnox-media-487
git fetch origin 5dd5290e8b7980ba2b99ec78289dcfba07a971bf
git checkout --detach FETCH_HEAD
test "$(git rev-parse 'HEAD^{tree}')" = 267de722230caa36b98f35f09bffabf163f42fe3
run=$(mktemp -d)
export CARGO_BUILD_JOBS=1 CARGO_TARGET_DIR="$run/model"
cargo test --manifest-path services/media-fs-core/Cargo.toml -- --test-threads=1
python3 verification/native-media/test_verify_writes.py
python3 verification/native-media/verify_writes.py "$run/write" --seed 48548701
python3 verification/native-media/verify.py "$run/read" --seed 21495aef33
```

The write campaign performs four boots per format (writer, cold reader, missing FLUSH and injected FLUSH failure). The reader regression adds two per format (clean and damaged). Each gate writes its `result.json` below the selected output directory. Use `--format fat32`, `--format exfat` or `--format ext4` to select a single format in either Python gate. The evidence retains digest comparisons, byte counts, device counters and the independent verdict. [Development results](../verification/native-media/evidence/write-development/README.en-ko.md) · [Independent results](../verification/native-media/evidence/write-independent/README.en-ko.md)

위 공개 커밋은 검증한 소스 트리와 같다. 새 체크아웃에서 위 명령을 순서대로 실행하면 형식별 네 번의 쓰기 관련 부팅과 두 번의 읽기 회귀 부팅을 재현할 수 있다. 결과는 `$run/write/result.json`과 `$run/read/result.json`에 기록된다. 호스트 파일시스템 도구가 재부팅한 게스트의 읽기 결과를 독립적으로 대조한다.
