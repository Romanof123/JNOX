# Read-only media verification / 읽기 전용 매체 검증

The follow-up test measures what happens when a submitted read remains outstanding through READY. [Disk wait versus secure ticket expiry / 디스크 대기와 보안 기한 만료](stall.md)

Four fresh boots of the same AArch64 kernel and secure ROM reached READY on QEMU 6.2.0. The non-secure caller read LBA 1 of a read-only virtio-blk disk and reported the result through EL3. Each boot's initial secure POLL returned `0x43464731` (CFG1). [Acceptance contract](contract.md) · [Raw evidence](evidence.zip)

| Disk | Controller and guest observation | Secure callback | Final POLL | BEGIN to callback¹ |
| --- | --- | --- | --- | ---: |
| Valid | One sector, 512 bytes, `0x43464732` | COMPLETE → 0 | CFG2 | 275 ticks |
| Corrupt | One sector, 512 bytes, `0xa19b37e4` | COMPLETE → −74 | CFG1 | 200 ticks |
| Valid disk with blkdebug EIO on LBA 1 | One attempted read, backend −5, virtio status 1, driver −5 | FAIL → −5 | CFG1 | 61 ticks |
| Device absent | Zero block events, driver −19 | FAIL → −5 | CFG1 | 56 ticks |

¹ Actual S-EL1 physical-counter samples at BEGIN and the terminal callback. The virtual timer ran at 62.5 MHz with a 1,250,000-tick deadline. Timing varies by run. The successful disk contained little-endian bytes `32 47 46 43` at offset 512. Sector 0 on the corrupt disk held that same accepted word, so an incorrect read of sector 0 would have reversed the outcome.

네 번 모두 같은 커널과 보안 ROM을 사용했다. 정상 디스크에서만 CFG2가 확정됐다. 손상된 디스크에서는 읽기 자체가 성공했고, 실제로 전달된 값을 보안 서비스가 거절했다. EIO 시험에서는 정상 디스크를 장착한 채 QEMU가 1번 섹터의 읽기에 오류를 주입했다. 장치가 없는 시험에서는 컨트롤러 요청이 발생하지 않았다. 물리 하드웨어의 고장이나 RPMB 인증, 전원 차단 후 복구는 별도 검증 대상이다.

## Evidence / 관측 자료

Each case directory contains raw UART, QEMU controller events, QMP device identity and I/O counts, plus GDB checkpoint records. The observer read the entire 512-byte DMA buffer and the device-written status byte from the NS kernel's linked queue. It sampled QMP counts at BEGIN, the callback, final POLL and READY. Successful reads transferred exactly the contents of LBA 1. The EIO run increased the failed-read count from zero to one. All attached disks had identical full-image SHA-256 before and after boot.

The GDB capture starts at EL3 reset and follows VERSION, prior POLL, BEGIN, COMPLETE or FAIL, and final POLL through the linked NS/EL3/S-EL1 checkpoints. It records the original register arguments, secure counter, secure reply and original NS return PC. The cold-boot ROM, kernel/firmware ELF hashes, source commits/trees, compiler versions and exact QEMU launch arguments are in `manifest.json` and the case-specific `boot.json`. [Pinned source revisions](sources.json)

The VERSION-only and 25-call storage regressions passed in ordinary and debugger-observed boots. Their eight ELF/ROM hashes and four UART outputs matched the preceding storage failure packet byte-for-byte. The four host suites passed 2, 7, 3 and 4 tests for TEE ordinary/storage and monitor ordinary/storage respectively. Sixteen mutations of the new media evidence were rejected. [Prior storage failure evidence](../tee-storage/failure-evidence.zip)

The released packet's `first-attempt/` directory retains the initial good capture and its original observer. The guest committed CFG2. The first observer rejected the evidence because it expected a multi-request batching event on a single request. The final check follows the three emitted controller events and QMP byte and operation counts.

원시 UART와 별도로 QEMU 블록 추적, 장치별 입출력 통계, 일반 세계 DMA 메모리와 보안 호출 레지스터를 검사했다. 첫 시도의 보관 기록에는 게스트 성공과 호스트 검증기의 판정 오류가 함께 들어 있다. 이전 VERSION·저장소 회귀 결과와 펌웨어 호스트 테스트도 같은 패킷에서 재생한다.

## Replay / 패킷 재생

From the repository root, extract to a fresh directory and replay using only Python's standard library. `replay.py` checks the entire archive inventory and file digests, then checks the actual observations. `controls.py` changes observations in memory to exercise the rejection paths.

```sh
python3 -m zipfile -e verification/tee-media/evidence.zip ../jnox-media-replay
python3 -B ../jnox-media-replay/replay.py ../jnox-media-replay
python3 -B ../jnox-media-replay/controls.py ../jnox-media-replay
```

## Cold boots / 빌드와 실제 부팅

Use Linux or WSL, Rust 1.95.0 with `aarch64-unknown-none`, the previously fetched Cargo dependencies, GNU AArch64 binutils and QEMU system AArch64 6.2 with its log trace backend. Run from the kernel repository root with the two standalone firmware checkouts beside it. Both output directory names must be fresh.

```sh
python3 -B verification/tee-storage/build.py \
  --kernel . --kernel-rev eff663e787f894dcf4027c9c15fa87f318e1d555 \
  --monitor ../JNOX-Secure-Monitor --monitor-rev b9c2535448e7809383d758cef6527a5d152c5dd4 \
  --tee ../JNOX-TEE --tee-rev aefa6fb72fa89add1c0f5f8e2bc9bed2ca4c236d \
  --media-profile --host-tests --out ../jnox-media-images
python3 -B verification/tee-media/run.py \
  --images ../jnox-media-images --out ../jnox-media-runs --archive ../jnox-media-runs.zip
```

The disk fixtures contain public diagnostic words. Secure state is volatile and resets on each boot. QEMU's software-injected block error exercises the guest's actual request, DMA completion and callback path.
