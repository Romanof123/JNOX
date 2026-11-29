# Safe configuration file on AArch64 virt / 안전 설정 파일 참조 설계

CAP-007 · CHG-077 · REQ-010/011/014 · VER-010/011/014. [Implementation and independent acceptance #483](https://github.com/Romanof123/JNOX/issues/483) · [Filesystem plan](filesystem-plan.en.md) · [한국어 파일시스템 계획](filesystem-plan.md)

## Use and authority / 용도와 권한

The reference is one configuration file named `/safe/config`. An isolated EL0 file service has exclusive block ownership. A packaged native client requests a named read or whole-file replacement over IPC. The service derives the caller's rights from the configured route and trusted caller identity. A reader cannot replace the file. The block grant stays with the service. The service serializes operations, checks the complete file before returning any bytes and accepts a maximum of 512 payload bytes, including an empty file. Other paths and oversized replacements fail before publication.

시험용 구성 파일 하나를 일반 앱에서 이름으로 읽고 통째로 교체한다. 블록 권한은 EL0 파일 서비스에만 부여한다. 서비스는 요청자 권한과 경로를 확인하고 전체 파일의 무결성을 확인한 뒤 데이터를 제공한다. 시험 프로필의 512바이트 한도는 제품 용량이나 복구 시간 목표와 별도로 정했다.

## Media and publication / 매체 형식과 반영 순서

The reference uses a private raw QEMU disk with at least three 512-byte sectors. An explicit offline provisioner initializes generation 1 in bank 0. Mount and recovery never provision, repair or write the disk. Block 0 is the sole publication record. Blocks 1 and 2 are data banks 0 and 1. All other sectors belong outside this profile. The format version fixes the single pathname. Integers are unsigned, little endian. CRC-32C uses the reflected Castagnoli polynomial 0x82f63b78 and initial and final XOR 0xffffffff.

| Commit sector bytes (half-open) | Meaning |
| --- | --- |
| 0–8 | ASCII `JNXSAFE1` |
| 8–16 | Generation, starting at 1 |
| 16–20 | File length from 0 to 512 inclusive |
| 20 | Active bank, equal to (generation − 1) modulo 2 |
| 21–24 | Zero |
| 24–28 | CRC-32C of all 512 active data bytes |
| 28–508 | Zero |
| 508–512 | CRC-32C of commit bytes 0 through 507 |

Unused bytes in the active data sector are zero. Each named read or replacement validates the publication record and active bank, including padding and generation. A replacement at the maximum generation fails before any write. After checking authorization, limits, active state and flush support, the service writes the inactive bank, completes the write and its flush, writes the new commit sector, then completes a second flush. Only then can it return a successful generation to the caller. Changes to other files or generic POSIX rename/fsync semantics are outside this single-file API.

호스트가 빈 시험 디스크를 명시적으로 초기화한다. 마운트 시에는 디스크를 수정하지 않는다. 0번 섹터가 유효한 세대와 데이터 뱅크를 지정한다. 교체는 비활성 뱅크 쓰기·플러시, 커밋 섹터 쓰기·플러시 순서로 진행하며 마지막 완료 뒤에만 앱에 성공을 반환한다. 포맷 버전, 길이·세대·뱅크, 헤더와 데이터 CRC 및 패딩을 확인한다.

## Recovery contract / 복구 판정

| Point of interruption or fault | Next mount or caller observation |
| --- | --- |
| Before the new commit record is submitted, including after data flush | The previously committed file remains readable. |
| Commit write submitted, final flush or acknowledgment outstanding | A complete valid old or new generation may be readable. If the commit or selected payload fails validation, report an integrity error and supply no file bytes. |
| Caller received success and storage honors completed flushes | A fresh mount must read the new generation and entire payload. No rollback to a previous generation is accepted as success. |
| Malformed or blank header, corrupt selected bank, ambiguous I/O or sync failure | Report failure. Do not silently select the other bank or format. A service that encounters an uncertain mutation requires a fresh mount before further use. |

CRC covers accidental corruption. A coherent replay of an entire older image or deliberately recomputed checksums requires a separate integrity mechanism. The model assumes exclusive volume ownership and a device that honors reported completions. The product must specify the response to unavailable configuration, independent authenticity or freshness requirements, media guarantees and startup deadlines. [Product decisions #162](https://github.com/Romanof123/JNOX/issues/162)

커밋 게시 전 중단에서는 이전 파일, 성공 응답 후 재마운트에서는 새 파일 전부를 요구한다. 커밋 도중 중단되면 완전한 이전·새 버전 중 하나 또는 명시적인 오류를 허용한다. 손상 시 다른 뱅크로 조용히 되돌리거나 기본값을 제공하지 않는다. 설정을 읽을 수 없을 때의 제품 동작, 매체 보장, 복구 마감시간은 제품별로 결정한다. CRC는 우발적 손상을 검출하며 위변조·전체 이미지 재생 방지는 별도 요구사항이다. [Virtio 1.2, §5.2.6.2](https://docs.oasis-open.org/virtio/virtio/v1.2/virtio-v1.2.html)

## Verification / 검증

Record actual process separation, permission denials, device completions and cold-boot file reads. Check the published generation, full payload, untouched sectors and all observed faults against independent input. Label process stops, constructed media corruption and host-only fault models separately. The independent reviewer chooses a new fixture. Physical power removal, board timing and product safety approval require additional evidence. [Acceptance and results](https://github.com/Romanof123/JNOX/issues/483)

Development exercised a 73-byte configuration and its 137-byte replacement. Independent verification exercised an empty initial file and a full 512-byte replacement. Both campaigns observed the old generation after the data-flush cutoff and the new generation after acknowledgment. An injected final-flush error returned an error to the caller and the remounted disk contained the complete successor. Following an uncertain failure, remount and inspect the validated generation and bytes before retrying. [Development observations and first trial](../verification/native-safety-volume/evidence/development/README.en-ko.md)

개발 시험과 독립 시험 모두 게시 전 중단 뒤 이전 파일을, 성공 응답 뒤 새 파일 전체를 읽었다. 마지막 플러시에 실패한 시험에서는 앱이 오류를 받았고 재마운트 뒤 새 파일이 확인됐다. 실패 시 어느 버전이 남았는지는 재마운트 후 세대와 내용으로 확인한다. [Independent results / 독립 판정과 실행 기록](../verification/native-safety-volume/evidence/independent/README.en-ko.md)

## Native application / 네이티브 앱 사용

Enable the `safety-volume` Cargo feature on `jnox-native`. The reference package runs one single-threaded application in slot 0 and the file service in slot 1. It routes IPC with `--ipc-route 0:1` and assigns `--block-write-owner 1` to the writable service. The cold reader uses a read-only service with `--block-read-owner 1`. The client gets a verified generation, byte count and the named file's bytes. A caller using a deadline supplies an absolute monotonic timestamp for the full operation. If it loses the reply to a replacement, it reads back the generation and contents before deciding whether to retry. [SDK implementation](../sdk/native-aarch64/rust/src/safety_volume.rs) · [Runnable caller](../examples/native-safety-volume/src/main.rs)

```rust
use jnox_native::safety_volume::{Client, MAX_FILE};

fn save_config(deadline_ns: u64, bytes: &[u8]) -> Result<u64, i64> {
    let mut files = Client::new(1, deadline_ns);
    files.replace(b"/safe/config", bytes)
}

fn load_config(deadline_ns: u64, out: &mut [u8; MAX_FILE]) -> Result<(u64, usize), i64> {
    let mut files = Client::new(1, deadline_ns);
    files.read(b"/safe/config", out)
}
```

Rust 앱은 `safety-volume` 기능을 선택하고 서비스 슬롯으로 IPC 요청을 보낸다. 읽기 성공 시 반환된 길이만큼 버퍼를 사용한다. 교체 성공 시 반환된 세대 번호로 어느 버전이 반영됐는지 확인할 수 있다. 교체 응답이 유실되면 다시 읽어 세대와 내용을 확인한다. 이 프로필의 앱 인터페이스는 위 Rust API다. 일반 POSIX 파일 디스크립터 통합과 복수 클라이언트 동시 접근은 별도 단계다.

With the AArch64 toolchain and QEMU available, run the gate on a new output directory. To supply independent test values, append `--initial FILE --replacement FILE`. Choose two different payloads of 0 through 512 bytes each. Outputs include disk images, per-boot UART and device statistics. [Runner](../verification/native-safety-volume/verify.py) · [Offline provisioning](../verification/native-safety-volume/image.py)

```sh
flock "$JNOX_LAB_ROOT/run.lock" python3 verification/native-safety-volume/verify.py "$NEW_OUT" --sectors 17
```
