# Native power-safe directory / 자체 다중 파일 안전 볼륨

CAP-007 · CHG-077 · REQ-010/011/014 · VER-010/011/014. [Acceptance #486](https://github.com/Romanof123/JNOX/issues/486) · [Single-file v1 and native client](safety-volume-reference.en-ko.md)

The native IPC client continues to read and replace complete named files. An offline provisioner assigns two through four ASCII basenames under `/safe/`. Each file has an independent generation, two commit copies and two payload banks. A package grants one EL0 service exclusive block access. Only the provisioner creates the volume and names. The existing JNXSAFE1 image retains its original single-path format, validation and two-flush acknowledgment.

기존 Rust IPC API로 파일을 이름별로 읽고 통째로 교체한다. 오프라인에서 2~4개의 파일 이름을 설정하며, 각 파일은 세대 번호, 커밋 사본 두 개와 데이터 뱅크 두 개를 갖는다. 파일 서비스가 블록 장치를 독점한다. v1 디스크는 기존 형식 그대로 동작한다.

## Disk layout / 디스크 형식

Sector size is 512 bytes. Integers are little endian. Every header ends with a CRC-32C at bytes 508 through 511 over the preceding 508 bytes, with the Castagnoli polynomial and initialization from v1. All unspecified bytes must be zero. Media must have at least `1 + 4 * count` sectors. Higher sectors belong outside the volume.

| Sector | Bytes and interpretation |
| --- | --- |
| 0, immutable directory | Bytes 0–7 contain `JNXSAFE2`. Byte 8 stores count 2–4. Four 32-byte slots start at byte 16. Each holds a one-byte length then 1–31 ASCII letters, digits, hyphens or underscores. Unused bytes and slots must be zero. Names must be unique and comparisons are case-sensitive. |
| File slot i | Base LBA is exactly `1 + 4*i`. Offsets 0 and 1 hold commit A and B, offsets 2 and 3 payload banks 0 and 1. Directory entries contain no device addresses. Slot identity determines disjoint extents even on malformed media. |
| Both commits | Bytes 0–7 contain `JNXFILE2`. From offset 8 the fields are generation (u64), size (u32, 0–512), bank (u8), slot index (u8) and name length (u8). At offset 24 store CRC-32C of the entire zero-padded 512-byte payload. At offset 28 store the name. Canonical bank is (generation − 1) modulo 2. Zero generation is invalid. |

Mount validates the directory and size without writing. Each request rechecks the immutable directory, the selected file's commit pair and the selected data. The service copies bytes to a client only after CRC, bounds and padding checks. Names and slot indices bind each commit to its file. Directory corruption can make the entire volume unavailable. A failed file-level integrity check leaves other independently valid files addressable.

## Commit and recovery / 커밋 및 복구

For replacement, both current commits must be identical, valid and refer to a valid payload. The service completes each step in order: write the inactive payload, flush, write new A, flush, write identical B, flush, then acknowledge the new generation. Uncertain submission or completion closes this mounted handle. Reading after such a failure requires a fresh mount. The device must honor earlier completed flushes. Mount never formats, repairs or migrates.

| Copies on fresh access | Outcome |
| --- | --- |
| Both valid and identical | Read and replace the published generation. |
| Only one canonical copy passes validation | Read the surviving generation and verify its data. Replacing this degraded file returns EROFS. A device read error propagates instead of being guessed as torn metadata. |
| A exactly one generation newer than B | Read the new A generation after data validation. Replacing this degraded file returns EROFS. |
| Both invalid, reverse order, generation gap, or distinct records at the same generation | Integrity failure (EBADMSG), no caller bytes. A mismatch in the selected data returns the same error. |

커밋은 비활성 데이터 쓰기·플러시, 커밋 A 쓰기·플러시, 커밋 B 쓰기·플러시 후에만 성공을 반환한다. 한 사본만 유효하거나 A가 B보다 정확히 한 세대 앞서면 유효한 내용을 읽을 수 있지만 해당 파일의 후속 교체는 거부한다. 선택된 데이터가 손상되면 이전 버전을 정상으로 제공하지 않는다. 인접 파일 영역은 변경하지 않는다. CRC는 우발적 손상 검출용이며, 매체 전체의 일관된 이전 상태 재생이나 두 메타데이터 사본의 동시 손상에 대한 가용성은 보장하지 않는다.

The acceptance uses independent data, a separate file client and block owner, abrupt QEMU termination at a publication boundary, cold remount, constructed torn copies and full disk comparison. Record actual exits, file bytes and flush counts, preserving the distinction between emulator interruption and constructed corruption. Physical power loss, storage failure modes, real-time interference, recovery deadlines and product safety acceptance require product-specific evidence.

## Application access / 앱 사용

Use the existing Rust `jnox-native` feature `safety-volume` with the same service slot and IPC route as v1. The broker recognizes the directory from sector 0. A package with a writable block grant can change a healthy file using its exact provisioned name. Up to 512 bytes are transferred per named operation. A read requires at most four sector reads (directory, A, B and payload). Replacement adds three whole-sector writes and three device flush completions. These operation counts bound work and do not establish a wall-clock response-time limit. [Client SDK and single-file packaging](safety-volume-reference.en-ko.md)

```rust
use jnox_native::safety_volume::{Client, MAX_FILE};

fn read_calibration(deadline_ns: u64, out: &mut [u8; MAX_FILE]) -> Result<(u64, usize), i64> {
    Client::new(1, deadline_ns).read(b"/safe/calibration", out)
}

fn save_config(deadline_ns: u64, bytes: &[u8]) -> Result<u64, i64> {
    Client::new(1, deadline_ns).replace(b"/safe/config", bytes)
}
```

각 경로의 세대는 독립적이다. 활성 데이터, 두 커밋 사본과 디렉터리를 확인한 뒤에만 읽기 결과를 내보낸다. 성공한 교체는 세 개의 쓰기와 세 번의 플러시를 완료한다. 손상된 사본을 재작성하는 정비 기능과 런타임 파일 생성·삭제는 후속 기능이다.

## Provision and verify / 초기화와 검증

Supply one regular host payload of 0–512 bytes per name. This creates a **new** raw image containing generation 1 for each file. The existing service opens it through its package-selected virtio block device. The independent gate creates its own new private images, boots a file service and an ordinary Rust caller, and saves per-boot device statistics and byte comparisons under the specified new output directory. [Provisioner](../verification/native-safety-volume/image_directory.py) · [Guest test runner](../verification/native-safety-volume/verify_directory.py)

```sh
python3 verification/native-safety-volume/image_directory.py "$NEW_IMAGE" \
    --file config "$CONFIG_BYTES" --file calibration "$CALIBRATION_BYTES" --sectors 23
flock "$JNOX_LAB_ROOT/run.lock" python3 verification/native-safety-volume/verify_directory.py \
    "$NEW_OUT" --initial "$CONFIG_BYTES" --calibration "$CALIBRATION_BYTES" \
    --replacement "$NEXT_CONFIG_BYTES" --seed 20261129 --count 2 --sectors 23
```

파일마다 0~512바이트 입력을 지정해 새 시험용 이미지에 세대 1을 준비한다. 위 게스트 시험은 별도 이미지에서 이웃 파일 읽기, 대상 교체, 중단과 재마운트를 확인한다. 디스크 안에서 쓰기 중단 뒤 어느 세대가 보이는지는 유효한 커밋 사본과 데이터로 판정한다.
