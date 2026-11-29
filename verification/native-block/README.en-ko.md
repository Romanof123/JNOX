# Native read-only sector service / 네이티브 읽기 전용 섹터 서비스

CAP-007 · CHG-077 · REQ-010/011/014 · DES-001/005/007 · VER-010/011/014. [Stage 2a](https://github.com/Romanof123/JNOX/issues/478) · [Filesystem plan](../../docs/filesystem-plan.en.md)

[Four boot configurations and complete sector readback / 네 가지 부팅과 섹터 실측](evidence/read-only-01/README.en-ko.md)

The separate writable profile adds sector writes, negotiated device flush and a cold readback. [Write grant, SDK and gate / 쓰기 권한과 콜드 부팅 검증](write-flush.en-ko.md)

| Boundary | AArch64 virt contract |
| --- | --- |
| Owner | An opt-in two-process FIFO package selects a single native EL0 owner slot. The other process gets EACCES before device discovery or buffer validation. The normal headless profile has no block grant. |
| Device | Single boot CPU, modern virtio-mmio block ID 2. Discover one device in the privileged 32-slot aperture. Require VERSION_1 and the device's read-only feature. Reject absent or ambiguous devices with ENODEV and a writable device with EROFS. |
| Request | SVC 212 selects capacity, submit, or reap. Capacity is measured in 512-byte sectors. Each read transfers exactly one sector. Sector equal to or above capacity returns ERANGE before queue publication. There is one outstanding request. |
| Ownership and progress | EL1 owns a fixed split queue, header, data and status. Only the completed 512 bytes are copied to a valid caller-writable span. Submit returns immediately. Reap returns EAGAIN while pending and ETIMEDOUT after one second of guest counter time without completion. An invalid completion quarantines the transport. Owner exit resets the device before storage can be reused. |
| Acceptance | The host prepares a disposable raw image, records its capacity and full hash, and checks every byte returned for first, middle and final sectors. It checks rejected operations and the disk hash after QEMU exits. Separate boots exercise absent-device and writable-backend controls. |

EL0 슬롯 하나에만 읽기 권한을 지정하고 MMIO와 DMA 버퍼는 커널이 소유한다. 용량은 실제 장치에서 읽은 512바이트 섹터 수다. 범위를 벗어난 섹터와 미허가 호출은 큐에 게시하기 전에 거부한다. 완료되지 않은 요청은 비차단으로 조회하며, 장치 시간 초과나 잘못된 완료가 발생하면 해당 전송을 격리한다. 첫·중간·마지막 섹터의 512바이트 전체와 종료 후 디스크 해시를 호스트가 대조한다. 쓰기·플러시·재시작 후 소유권 이전·마운트·실물 복구는 상위 계획에 남아 있다.

The transport follows the existing native virtio-net and tablet driver's privileged Device mappings, non-cacheable identity-mapped queue storage, volatile accesses and ordering barriers. The block request uses the split-queue and MMIO layout plus the block IN, status and capacity fields. [Virtio 1.2 §§2.7, 4.2, 5.2](https://docs.oasis-open.org/virtio/virtio/v1.2/virtio-v1.2.html)

## SDK and gate / SDK와 재현

Select the native Rust SDK feature `block` and grant the intended slot with `--block-read-owner SLOT`. The owner obtains the device's sector count, submits one LBA and calls reap with a 512-byte writable slice. Reap succeeds with 512, or reports EAGAIN until a later call. The SVC's diagnostic selector exposes the 16-bit submission and completion indices and the last actual used head ID, used length and device status. Queue indices wrap modulo 65,536. The used length for one successful read is 513 including the status byte. SVC 212 returns native negative errno values. Device timeouts or malformed completions close this boot's transport; the DMA memory stays reserved. The fixed profile handles a static, read-only backend and uses the existing bounded full-device reset on owner exit. [Rust SDK](../../sdk/native-aarch64/rust/src/block.rs) · [Native caller](guest/src/main.rs) · [Privileged transport](../../kernel/src/native_virtio_blk.rs)

From a complete source checkout, run with the same serialized lab lock as the other native guest gates. Supply a fresh output directory and an independent seed, or pass `--disk PATH` for a prepared disk containing at least three whole sectors. The runner makes a private copy of supplied input. It saves launch commands, UART, readback bytes, queue fields and hashes under the output directory.

```sh
flock "$JNOX_LAB_ROOT/run.lock" python3 verification/native-block/run.py "$NEW_OUT" \
    --sectors 17 --seed a10479f023
```

The two-role package runs the unauthorized client first and then the authorized reader. Three cold boots of that kernel cover the read-only, absent and writable-backend cases. A fourth boot omits the package grant entirely, so both ordinary callers expect ENOSYS. The positive host comparison includes all 1,536 bytes and verifies the original disk hash after QEMU stops. [Independent fixture generator and checker](fixture.py)

Rust SDK의 `block` 기능과 패키지의 `--block-read-owner SLOT`이 허가 프로필을 선택한다. EL0 앱이 1개 섹터를 제출하고 512바이트 버퍼로 결과를 받는다. 위 명령은 읽기 전용 장치, 장치 없음, 쓰기 가능한 장치 거부, 기능을 선택하지 않은 일반 패키지를 차례대로 실행한다. 장치가 반환한 큐 번호·길이·상태와 세 섹터의 원본 바이트를 각각 검사하고 디스크가 그대로인지 종료 후에 대조한다.
