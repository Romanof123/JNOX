# DOS FAT12 and FAT16 development results / DOS FAT12·FAT16 개발 검증

All 25 Rust core tests, four Python host tests and 18 serial guest boots passed for #492. Six boots per format exercised FAT12, FAT16 and the FAT32 regression on a single Cortex-A72 in AArch64 QEMU 6.2.0 `virt` with virtio-blk. The application issued pathname requests to a native EL0 file service which held the block grant. The measured commit was `e5056f6245e4b407b100d1126a8fe5da5976c297`. The publicly fetchable checkout `edacbbe0d7462f4420354622a1c39cc7b34ca56a` has the same Git tree `7589624b77ab68caf619ce65135ec5367f7da3cd`. [Acceptance #492](https://github.com/Romanof123/JNOX/issues/492) · [Public test source](https://github.com/Romanof123/JNOX/tree/edacbbe0d7462f4420354622a1c39cc7b34ca56a) · [Scope and limits](../../../../docs/dos-fat-media.en-ko.md) · [Measurements](receipts.json)

| Standard volume | Disk bytes | Data clusters / fixed root entries | First two file sectors | Protected root overwrite | Normal write: sector writes / flushes |
| --- | ---: | --- | --- | --- | --- |
| FAT12 | 1,474,560 | 2,847 / 224 | 372 and 373 | `EACCES` | 2 / 1 |
| FAT16 | 16,777,216 | 32,481 / 512 | 288 and 289 | `EACCES` | 2 / 1 |
| FAT32 regression | 67,108,864 | Cluster-based root | 2052 and 2053 | Separate DOS attribute probe applies to FAT12 and FAT16 | 2 / 1 |

1. The read-only client read the complete 8,579-byte `/media/DOCS/HELLO.BIN`, 43-byte `/media/ROOT.BIN` and empty `/media/EMPTY.BIN`, and checked EOF, missing path, traversal and read-only refusal. A separate boot on a copy with a damaged boot signature returned `EBADMSG`. Both whole images remained unchanged. On the real FAT12 fixture, `mshowfat` reported clusters 341 through 357. The packed link for cluster 341 began at FAT byte 511 and continued into the next sector, yielding successor 342 in both FAT copies.
2. A writable client sought to offset 509 and replaced 43 bytes in the nested file. The client observed its acknowledgment and immediate readback; the device recorded two 512-byte writes and one flush. A cold reader returned all 8,579 updated bytes. For each volume, the host compared all disk bytes to the expected postimage, ran `fsck.fat -n` and used `mcopy` to extract and compare the nested, root and empty files. On both DOS formats, the protected root file, marked with `mattrib +r`, rejected an attempted write with `EACCES` and retained its exact contents.
3. A device missing FLUSH returned `ENOTSUP` with zero writes and an intact input image. An injected FLUSH failure returned `EIO` after two sector writes; subsequent reads and writes on that mount returned `EIO`. This is a failure with uncertain persistence. The full-image tests use QEMU-backed files. Physical power-cut behavior, on-board timing, allocation, create, delete and resize require separate verification.

The six added Rust test groups cover fixed-root padding, BPB geometry and FAT capacity, mirrored entries and FAT16 status flags, malformed or cyclic chains, shared data, protected writes and the packing of FAT12 links across sector boundaries. These cases run against model disks. In the guest the deliberately damaged control changes the boot signature, while the successful FAT12 read traverses the real boundary entry. The first execution of the model and guest suite passed. During staging the WSL clone needed an explicit local fetch to see the combined source before the run began.

## 재현 / Reproduction

Use a Linux checkout with Git, Cargo and Rust target `aarch64-unknown-none-softfloat`, Clang/LLVM, Python 3, `qemu-system-aarch64`, dosfstools and mtools in `PATH`. Run these commands serially. A shared test host may run the block under its existing build lock. The optional gates for exFAT and ext4 use additional tools; the three FAT commands below use `mkfs.fat`, `fsck.fat` and mtools. Host volume IDs and timestamps can vary between runs, so each run constructs its own expected postimage.

```sh
set -eu
git clone https://github.com/Romanof123/JNOX.git jnox-fat-492
cd jnox-fat-492
git fetch origin edacbbe0d7462f4420354622a1c39cc7b34ca56a
git checkout --detach FETCH_HEAD
test "$(git rev-parse 'HEAD^{tree}')" = 7589624b77ab68caf619ce65135ec5367f7da3cd
run=$(mktemp -d)
export CARGO_BUILD_JOBS=1 CARGO_TARGET_DIR="$run/model"
cargo test --manifest-path services/media-fs-core/Cargo.toml -- --test-threads=1
python3 -m unittest discover -s verification/native-media -p 'test_*.py'
for fmt in fat12 fat16 fat32; do
    python3 verification/native-media/verify.py "$run/$fmt-ro" --format "$fmt" --seed 049201110820
    python3 verification/native-media/verify_writes.py "$run/$fmt-rw" --format "$fmt" --seed 049202110820
done
```

## 한국어

실제 표준 도구로 포맷한 FAT12·FAT16과 기존 FAT32 회귀 시험에서 형식당 6회, 총 18회 개별 부팅했다. 호스트 Rust 시험 25개와 Python 시험 4개도 모두 통과했다. 위 공개 커밋은 검증에 사용한 로컬 커밋과 전체 소스 트리가 같다. 장치 모델은 단일 Cortex-A72의 AArch64 QEMU `virt`다.

정상 읽기와 부트 서명을 손상시킨 읽기 거부를 별도로 확인했다. FAT12 파일은 실제로 341~357번 클러스터에 배치됐다. FAT 사본 두 개에서 341번의 압축 항목이 바이트 511과 512에 걸쳤으며 다음 클러스터는 342였다. FAT12·FAT16 모두 읽기 전용 속성을 부여한 루트 파일은 `EACCES`로 쓰기를 거부했다. 일반 파일의 오프셋 509부터 43바이트를 바꾸는 동안 섹터 두 개 쓰기와 플러시 한 번이 성공했고, 새 게스트에서 파일 8,579바이트 전체를 읽었다. 호스트는 전체 디스크 예상값, 루트 파일, 빈 파일 및 파일시스템 검사 결과까지 확인했다.

FLUSH 기능이 없는 장치는 쓰기를 시작하지 않았다. FLUSH 오류 주입 시 요청과 같은 마운트의 후속 읽기·쓰기에서 `EIO`가 발생했다. 모델의 비정상 FAT 체인·미러·공유 데이터 시험과 게스트의 부트 서명 손상 시험은 별개다. 실물 매체 전원 차단·복구 시간·파일 생성 및 크기 변경은 이 시험 범위 밖이다. 위 명령은 새 디렉터리에서 세 형식을 순차 검증하며 각 실행의 `result.json`에 결과를 남긴다.
