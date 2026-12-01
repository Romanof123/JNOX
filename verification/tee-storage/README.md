# Volatile TEE storage transport / 휘발성 TEE 저장 전송

The ordinary profile boots the register-only VERSION service. The storage profile builds both firmware crates with `storage-bench` and the kernel with `tee-storage-bench`. Supply the JNOX kernel repository, the standalone JNOX-Secure-Monitor repository and the standalone JNOX-TEE repository as separate checkout paths. The runner uses the existing `verification/tee-smc` ELF packer, symbol reader and GDB protocol client from this JNOX checkout. [Integration issue #524](https://github.com/Romanof123/JNOX/issues/524)

Linux/WSL needs Python 3.10+, Rust/Cargo 1.95.0, `aarch64-unknown-none`, GNU AArch64 binutils and QEMU 6.2. Run from `verification/tee-storage`, set the three source paths and choose a fresh output directory.

```sh
set -eu
work=$(mktemp -d)
python3 -B build.py --kernel "$kernel" --kernel-rev e5c2910fffec742f912e1cdf51560037793ddf42 \
  --monitor "$monitor" --monitor-rev 23811d1da2af86e3ad4a4c167f00a2420a29a742 \
  --tee "$tee" --tee-rev 30f8b857ebb3d0a50cc12c91325281a734f56480 --out "$work/images"
for profile in version storage; do
    python3 -B observe_storage.py --images "$work/images" --out "$work/$profile-uart" --profile "$profile"
    python3 -B observe_storage.py --images "$work/images" --out "$work/$profile-trace" --profile "$profile" --trace
done
```

Each invocation launches one Cortex-A72 on TrustZone-enabled QEMU virt with virtual instruction counting and a 62.5 MHz architectural timer. Each writes the raw UART, QEMU stderr, hashes, actual command and verdict. Traced runs also retain the observed instruction bytes, register values and secure-world transitions in `events.jsonl`. The storage oracle checks the 17 requests, live tickets, data and error responses, secure deadlines and the original kernel continuation. It compares the non-secure foreground digest in RAM with the independent expected value. Results use guest counter ticks. Host watchdog failures have their own error in `result.json`.

세 저장소의 경로를 각각 지정한다. 한 번에 가상 CPU 하나로 부팅하고 원본 UART와 이미지 해시를 남긴다. 계측 실행에서는 원래 커널의 SMC와 복귀 주소, EL3 전이, 보안 EL1의 카운터 명령과 응답값을 직접 기록한다. 20 ms는 가상 카운터 1,250,000틱이다. 시험 데이터와 상태는 콜드 부팅마다 초기화된다. 저장 매체의 영속성과 실보드에서의 시간 보장에는 별도의 검증이 필요하다.

## Observed results / 실측 결과

The two ordinary VERSION boots returned 1.0. Both storage boots completed all 17 requests and reached READY. GDB followed every storage request from NS-EL1 PC 0x402000c8 into the monitor, through S-EL1 and back to NS-EL1 PC 0x402000cc. The secure payload read CNTPCT_EL0 at PC 0x200a4. During the first pending request, the normal kernel wrote its 25-byte foreground result, checksum 0xfd1a4681, to non-secure RAM. An independent read at the following SMC confirmed both values.

| Storage operation | Actual secure result | Secure timer interval from BEGIN |
| --- | --- | --- |
| Second BEGIN while active | −16, pending ticket retained | 86 ticks |
| Late COMPLETE, no intervening POLL | −110, old setting 0x43464731 retained | 1,250,044 ticks |
| POLL before and after expiry | 0, then −110 with the old setting | 68 and 1,250,044 ticks |
| COMPLETE with the wrong word | −74, old setting retained | 68 ticks |
| COMPLETE using a stale ticket | −116, live ticket retained | 68 ticks |
| COMPLETE using live ticket 4 | 0, next POLL read 0x43464732 | 207 ticks |

The release inputs comprised 204 OS files and 15 files from each standalone firmware repository. The builder exported and rehashed the Git blobs before invoking Cargo. The previous local build used files with checkout-specific line endings and one differing documentation file. All eight ELF/ROM hashes, four UARTs and two architectural event traces matched the canonical rebuild byte for byte. The first storage-enabled TEE compile at 54b3c20 stopped on an out-of-range assembly fixup; commit 30f8b85 corrected materialization of the secure state address. The packet retains the build error and earlier receipts. The final host suites passed 2 and 6 TEE tests, and 3 and 4 monitor tests in the ordinary and storage configurations.

일반 VERSION 부팅 2건과 저장 프로필 부팅 2건이 모두 통과했다. TEE에서 직접 읽은 카운터 기준으로 지연 COMPLETE와 만료 POLL은 각각 1,250,044틱에 만료를 판정했다. 잘못된 워드와 이전 티켓은 기존 설정을 보존했고, 유효한 티켓 4는 BEGIN 후 207틱에 새 설정을 적용했다. Git의 정규 파일로 다시 빌드한 이미지와 이전 실행의 UART·전이 기록도 바이트 단위로 일치했다.

Extract the [evidence packet](evidence.zip) into a new directory. Run `sha256sum -c SHA256SUMS` and `python3 -B replay.py .` there. Replay checks the raw UART, counter instruction, request and response registers, exception levels, EL3 security selection, secure deadline and original return PC.

[Source revisions for the three repositories / 세 저장소의 소스 리비전](sources.json). The local kernel build commit and the public caller commit identify the same Git tree.
