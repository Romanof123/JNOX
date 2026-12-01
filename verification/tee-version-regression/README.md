# J-NOX TEE VERSION regression / TEE 버전 조회 회귀 시험

The public main revision `ab44eaf18483dc93228827d89a2a6a292d910734` passed ordinary and diagnostic cold boots on QEMU 6.2.0. Its Git tree is `91dee7c92a4e2c11db96992e003c89d6afdbcfe1`. Both used the EL3 monitor and Secure EL1 TEE published at `3938e56f04ef5e7853e0a413cd27e04820659e4e`. The runner connected the original #510 GDB observer to a single Cortex-A72 with TrustZone enabled. [Current kernel and observer](https://github.com/Romanof123/JNOX/tree/ab44eaf18483dc93228827d89a2a6a292d910734/verification/tee-smc) · [Pinned firmware](https://github.com/Romanof123/JNOX/tree/3938e56f04ef5e7853e0a413cd27e04820659e4e/firmware)

| Build / 구성 | Request / 요청 | Result x0–x3 / 결과 | Secure entries / TEE 진입 |
| --- | --- | --- | ---: |
| Ordinary | VERSION | (0,1,0,0) | 1 |
| Diagnostic | VERSION | (0,1,0,0) | 1 |
| Diagnostic | Unknown project function | (−1,0,0,0) | 0 |
| Diagnostic | VERSION with x1=1 | (−2,0,0,0) | 1 |
| Diagnostic | VERSION | (0,1,0,0) | 1 |

All five calls resumed at the original non-secure EL1 PC 0x402000a0, following SMC at 0x4020009c. Both kernels printed `JNOX M1 READY`. Each of the four diagnostic calls preserved 57 seeded registers. At the three secure entries all 57 registers sampled there were zero. The build and both observers exited 0. QEMU stopped under the observer after the guest reached READY. The fresh six image hashes, both serial transcripts and both debugger event streams match the #510 reference bytes. `reference.json` identifies the exact old records.

일반 부팅은 버전 1.0을 한 번 조회했다. 진단 부팅은 정상·미지원 함수·예약 인자 오류·정상 재호출 순서로 네 번 실행했다. 다섯 호출 모두 원래 비보안 커널 PC에 복귀했고 두 커널 모두 READY를 출력했다. 새 이미지 여섯 개의 해시, 두 UART 기록 및 두 디버거 이벤트 기록이 #510의 해당 기록과 바이트 단위로 일치했다. 시험 대상은 단일 가상 CPU의 레지스터 기반 버전 서비스다.

The first extraction used Windows CRLF conversion. It produced identical binaries and passed both boots. The final extraction checked 275 kernel, board and observer files plus 25 firmware files against their original Git blob hashes before compiling. This packet contains the final receipts. Rust emitted two build-script warnings about unregistered cfg names `jnox_ordinary_prop` and `jnox_native_proportional`. The harness also compiled the default kernel for the image comparison. This run exercised the ordinary and diagnostic profiles.

## Verify or boot the included images / 결과 확인 및 재실행

After extracting, run `python3 -B check_receipts.py` from this packet to verify its checksums, original observer, image identities and boot results. On Linux or WSL with QEMU 6.2.0 and `aarch64-linux-gnu-nm`, run the two boots serially from the packet root. Each output directory must be new.

```sh
set -eu
for mode in ordinary diagnostic
do
  python3 -B harness/observe.py --mode "$mode" --kernel "images/$mode.elf" \
    --monitor images/monitor.elf --tee images/tee.elf --bios images/combined.bin \
    --out "repeat/$mode"
done
```

## Rebuild / 원본에서 빌드

Use Rust/Cargo 1.95.0 with the `aarch64-unknown-none` target. The original builder requires a fresh output directory. The commands below fetch the two public source revisions into a new temporary directory using Git's LF settings, then run the builder supplied by the main tree.

```sh
set -eu
work=$(mktemp -d)
repo="$work/JNOX"
main=ab44eaf18483dc93228827d89a2a6a292d910734
firmware=3938e56f04ef5e7853e0a413cd27e04820659e4e
git init -q "$repo"
git -C "$repo" config core.autocrlf false
git -C "$repo" config core.eol lf
git -C "$repo" remote add origin https://github.com/Romanof123/JNOX.git
git -C "$repo" fetch --depth=1 origin "$main" "$firmware"
git -C "$repo" checkout -q --detach "$main"
git -C "$repo" archive "$firmware" firmware | tar -x -C "$work"
python3 -B "$repo/verification/tee-smc/build_images.py" --kernel "$repo" \
  --monitor "$work/firmware/JNOX-Secure-Monitor" --tee "$work/firmware/JNOX-TEE" \
  --out "$work/images"
diff images/sha256.json "$work/images/sha256.json"
```

[Download the test images, debugger traces, UART and offline checker / 이미지·원본·재현 도구](ab44eaf1.zip). ZIP SHA-256 `8ba958a639313c3726791dedf8aeaa2ce635759ac3e28aae3c283f35ef297251`.
