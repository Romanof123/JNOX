# Native sector writes and ordered flush / 네이티브 섹터 쓰기와 플러시

CAP-007 · CHG-077 · REQ-010/011/014 · DES-001/005/007 · VER-010/011/014. [Stage 2b](https://github.com/Romanof123/JNOX/issues/481) · [Read-only predecessor](README.en-ko.md)

[Measured device completions, controls and full-file comparisons / 장치 완료값·거부 사례·파일 전체 실측](evidence/write-flush-01/README.en-ko.md)

| Contract | Selected headless AArch64 virt FIFO profile |
| --- | --- |
| Authority | The package grants one slot with `--block-write-owner SLOT` or `--block-read-owner SLOT`. Only the write owner can submit or reap mutations. Rights come from the currently scheduled slot. A peer and a read-only owner receive EACCES before buffer validation or queue access. The write grant requires one writable device. |
| Data and ordering | Each write submits one in-range 512-byte sector. EL1 first copies the caller's complete readable span into its own fixed DMA buffer. A second submit returns EBUSY while a request awaits reap. A write followed by a flush requires two distinct successful completions in that order. |
| Device | Negotiate modern VERSION_1 and, for a writable medium, FLUSH bit 9 only if offered. OUT has a device-readable header and data with a one-byte device-written status. FLUSH has a header with sector 0 and a one-byte device-written status. A read-only device cannot satisfy the write profile. |
| Failure | Out-of-range returns ERANGE before publication. An unnegotiated FLUSH returns ENOTSUP without submission. While outstanding, reap returns EAGAIN. A missing completion at the one-second guest counter timeout or malformed completion quarantines the device. A failed flush returns an error and cannot acknowledge storage success. |
| Verification | Two host-selected 512-byte payloads target the middle and last sectors of a newly created private raw disk. The writer's queue completions and device status must pass before shutdown. A second VM reads the same disk through the read-only profile. Compare the entire disk to the expected postimage and independently check the selected guest readbacks. |

단일 네이티브 슬롯에 쓰기 권한을 명시적으로 부여한다. 커널이 512바이트 원본을 전용 DMA 버퍼로 복사한 뒤 한 요청씩 제출한다. 두 OUT 요청을 각각 회수한 뒤 실제 장치 FLUSH를 별도로 제출·회수한다. 유효하지 않은 섹터, 쓰기 권한이 없는 슬롯과 제공되지 않은 FLUSH는 링을 변경하기 전에 거부한다. 호스트는 새로 만든 전용 파일만 QEMU에 연결하고, 두 번째 가상 머신에서 같은 파일을 읽어 수정된 섹터와 나머지 바이트를 모두 대조한다. 파일시스템 형식, 비정상 전원 차단과 실물 보존은 후속 단계에 남는다.

Virtio 1.4 specifies the conditions for a completed write to become stable. This profile selects the case in which the driver observes the OUT completion before submitting and completing FLUSH. The acceptance workload measures an orderly virtual restart on its selected QEMU and host backend. [OASIS Committee Specification 01, §5.2.6.2](https://docs.oasis-open.org/virtio/virtio/v1.4/cs01/virtio-v1.4-cs01.html)

## Native SDK / 네이티브 SDK

Enable the Rust SDK feature `block`. The package builder accepts one of the read and write grants in a two-process headless virt FIFO package. A write owner can also read sectors. SVC 212 uses `x0` for the operation and returns a signed result in that register. [Rust SDK](../../sdk/native-aarch64/rust/src/block.rs) · [Packaged caller](write-guest/src/main.rs) · [Transport](../../kernel/src/native_virtio_blk.rs)

| Rust function | Operation | Arguments after operation | Success |
| --- | ---: | --- | --- |
| `submit_write(lba, &sector)` | 4 | `x1=lba, x2=readable 512-byte address` | 0 when submitted |
| `submit_flush()` | 5 | `x1=x2=0` | 0 when submitted |
| `reap_mutation()` | 6 | `x1=x2=0` | 512 for OUT, 0 for FLUSH |
| `metric(Metric::FlushNegotiated)` | 3 | `x1=5, x2=0` | 1 when feature bit 9 was accepted, otherwise 0 |

On EAGAIN the owner can yield and retry reap. A successful mutation's used head is 0 and its used length is 1, the actual device-written status byte. Reap checks that byte and the used index before acknowledging the operation. An invalid source span gives EFAULT before submission. The caller retains the original source as soon as submit returns. 읽기·쓰기 권한은 패키징 시 하나만 선택한다. 쓰기 권한 소유자는 섹터를 읽을 수도 있다. 원본 버퍼는 제출 즉시 다시 쓸 수 있다. 완료 대기 중에는 EAGAIN을 받아 양보한 뒤 다시 회수하고, 쓰기 512바이트 또는 플러시 0바이트의 결과를 확인한다.

## Run / 재현

From a full checkout, use the same serialized lock as the other native guest gates and a new private output directory. The default creates a disposable 17-sector regular image. Supply independent regular files with the three input options below for a byte-for-byte replay. The runner copies all inputs before building or attaching a disk. [Host gate](write_runner.py)

```sh
flock "$JNOX_LAB_ROOT/run.lock" python3 verification/native-block/write_runner.py "$NEW_OUT" \
    --disk "$PREIMAGE" --payload-middle "$MIDDLE_512" --payload-last "$LAST_512"
```

입력 파일 없이 같은 명령에 `--sectors 17 --seed ab481f29`를 주면 재현 가능한 디스크와 서로 다른 두 페이로드를 생성한다. 실행기는 부팅 전 예상 이미지를 만들고 쓰기·플러시 완료 후와 읽기 전용 재부팅 후에 매번 파일 전체를 대조한다. 별도 VM은 읽기 권한 소유자의 변경 거부, 읽기 전용 매체 거부, 장치가 FLUSH를 제공하지 않을 때의 거부를 각각 검사한다.
