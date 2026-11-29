# Independent removable-media verification / 외부 매체 독립 검증

**PASS for the three tested read-only profiles / 시험한 세 읽기 전용 프로필 통과.** A verifier rebuilt commit `4e27561f8edabc3fc18d4b169abf4e44e3193a7f` in a clean detached checkout. Eleven host model tests and six fresh QEMU 6.2.0 AArch64 virt boots passed. The verifier chose different source bytes for each format before integration finished. The application returned all 12,450 nonempty file bytes across the three images. The empty file was present in each external listing and returned zero bytes. [Issue #485](https://github.com/Romanof123/JNOX/issues/485) · [Measurements](observations.json) · [Development gate](../development/README.en-ko.md)

| Format | Standard formatter, population and fixture check | Additional independent extraction | Nested / root bytes | QMP reads, valid / damaged |
| --- | --- | --- | ---: | ---: |
| FAT32 | `mkfs.fat -F 32 -s 1`, mtools, `fsck.fat -n` | 7-Zip 25.01 FAT handler | 4,113 / 19 | 310 / 1 |
| exFAT | `mkfs.exfat -c 4096`, FATtools 1.1.23, `fsck.exfat -n` | Sleuth Kit 4.11.1 `fls` and `icat` | 4,130 / 20 | 115 / 12 |
| ext4 | `mke2fs -b 4096 -I 256 -O none,extent,filetype -d`, `e2fsck -fn`, `debugfs` | 7-Zip 25.01 Ext handler | 4,147 / 21 | 251 / 1 |

Each format used a new 64 MiB volume. The client read `/media/DOCS/HELLO.BIN` and `/media/ROOT.BIN` through the EL0 service in requests of up to 511 bytes. Exact EOF and offset `u64::MAX` yielded zero bytes. The empty file and beyond-EOF checks preserved the sentinel buffer. Client block capacity returned `EACCES`, a file write returned `EROFS`, a missing file returned `ENOENT`, and parent traversal returned `EINVAL`. QMP reported zero writes, flushes and failed I/O in every boot. SHA-256 over the entire regular image before launch, after shutdown, and on the independently copied artifact agreed for each trial.

Each bad-media boot rejected its fixture with `EBADMSG` and preserved its 512-byte buffer. The controls covered an invalid FAT32 boot signature, invalid exFAT boot checksums and an invalid ext4 superblock magic. The SHA-256 of all three rejected UART streams was `fa9bd8ffe16a74d3cf3ea79dce7ba62be82f1c6eb7b75e7566fff41dcfcb4cc2`. The observer collected live QMP counters after the guest completion line. Separate process-exit or service-shutdown measurements were outside this run. [Per-boot UART hashes and status rows](observations.json) · [Native client](../../../../examples/native-media-fs/src/main.rs)

An additional host executable linked the production reader to a read-only file adapter. For each real image it compared 70 offset/width combinations against the independently generated file. Offsets straddled the 512-byte and 4 KiB boundaries, the last byte and EOF. Transfer widths were 1, 2, 7, 511 and 512. Twelve further checks per image covered invalid widths, directory/file confusion, dot and empty components, traversal, non-ASCII bytes, five components, 63/64-byte paths and case handling. Lowercase resolved the uppercase fixture names on FAT32 and exFAT. ext4 returned `ENOENT`. A 63-byte path with a long single component returned `ENOTSUP` on FAT32 and `ENOENT` on exFAT/ext4. All rejected calls preserved the caller buffer. These 246 checks ran against the host reader. The six boots exercise the application and service together. [Boundary probe](bounds.rs)

The first additional reader, 7-Zip 25.01, could open FAT32 and ext4 but had no exFAT handler. Sleuth Kit initially needed the `libbfio1` runtime in the private tools directory. Its successful listing and extraction covered all three exFAT entries. The clean checkout passed the guest trials on its first attempt. Coverage is limited to the specified format flags, geometry and example contents. Other FAT names and allocation layouts, non-ASCII exFAT interoperability, ext4 journaled or checksummed configurations, disk-wide allocation consistency, physical devices, writes and recovery need separate qualification.

새 체크아웃에서 포맷별로 다른 이진 데이터를 넣고 QEMU를 정상·손상 이미지별로 새로 부팅했다. 세 정상 이미지에서 일반 앱이 중첩 파일과 루트 파일의 12,450바이트 전체를 읽었다. 빈 파일, 파일 끝, 최대 오프셋에서 반환 길이는 0이었다. 원시 디스크 권한 거부, 쓰기 거부, 없는 파일, 상위 경로 차단의 오류도 확인했다. 손상 이미지 세 개는 모두 `EBADMSG`를 반환했고 버퍼 값이 유지됐다. 부팅 전후와 별도 사본의 디스크 전체 해시가 모두 일치했다. QMP에서 관측한 쓰기와 플러시는 전부 0회였다.

별도 호스트 판독기로 FAT32·ext4에는 7-Zip을 사용했다. 7-Zip이 exFAT를 지원하지 않아 Sleuth Kit와 누락된 `libbfio1`을 임시 경로에 풀고, 디렉터리를 조회해 세 파일을 다시 추출했다. 실제 볼륨을 연 호스트 모델에서 섹터·클러스터·EOF 경계 210건과 이름·버퍼 길이 제한 36건을 추가로 확인했다. 이 결과의 범위는 표에 명시한 읽기 프로필이며 물리 매체, 디스크 전체 정합성, 쓰기, 복구 및 제품 기능안전 승인은 별도 검증 대상이다.

## Reproduce / 재현

The local measurement commit `4e27561f8edabc3fc18d4b169abf4e44e3193a7f` and public reproduction commit `eca714c0fd93471544ab99168abc295152cc51ce` both reference Git tree `34f543ff297ebbe9647fbc8bb7daf55fe0f3b8d4`. 아래 명령은 독립 측정 때 사용한 소스와 트리 해시가 같은 공개 커밋을 체크아웃한다. [Public source commit](https://github.com/Romanof123/JNOX/commit/eca714c0fd93471544ab99168abc295152cc51ce)

Use the native AArch64 toolchain and standard tools from the [runner](../../verify.py). Keep this evidence directory accessible as `$IV` while checking out the tested source. The following commands use new private output directories. Formatter serial numbers, UUIDs and timestamps can change a new volume's digest. Reproduction compares each run's before/after digests and the deterministic payload bytes. [Input definition](make_inputs.py) · [Independent comparison](audit.py)

```bash
set -euo pipefail
umask 077
git checkout --detach eca714c0fd93471544ab99168abc295152cc51ce
test "$(git rev-parse 'HEAD^{tree}')" = 34f543ff297ebbe9647fbc8bb7daf55fe0f3b8d4
test -z "$(git status --porcelain)"
run=$(mktemp -d)
python3 "$IV/make_inputs.py" "$run/src"
export CARGO_NET_OFFLINE=true CARGO_BUILD_JOBS=1
cargo test --manifest-path services/media-fs-core/Cargo.toml --target-dir "$run/model"
rustc --crate-type=rlib --crate-name jnox_media_fs --edition=2021 \
  services/media-fs-core/src/lib.rs -o "$run/libjnox_media_fs.rlib"
rustc --edition=2021 --extern "jnox_media_fs=$run/libjnox_media_fs.rlib" \
  "$IV/bounds.rs" -o "$run/bounds"
for fmt in fat32 exfat ext4; do
  python3 verification/native-media/verify.py "$run/$fmt" --format "$fmt" \
    --seed 69763438352d7631 --payload "$run/src/$fmt/nested" \
    --root-payload "$run/src/$fmt/root"
  "$run/bounds" "$fmt" "$run/$fmt/$fmt/$fmt.raw" "$run/src/$fmt/nested"
done
volume="$run/exfat/exfat/exfat.raw"
extract="$run/exfat/exfat/tsk"
mkdir "$extract"
fls -r -p -f exfat "$volume" > "$extract/listing.txt"
while read -r key member; do
  inode=$(awk -v name="$member" '$3==name {sub(":$","",$2); print $2}' "$extract/listing.txt")
  icat -f exfat "$volume" "$inode" > "$extract/$key"
done <<'FILES'
nested DOCS/HELLO.BIN
root ROOT.BIN
empty EMPTY.BIN
FILES
python3 "$IV/audit.py" "$run" "$run/src" "$SEVENZIP"
```
