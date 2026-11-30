# Native permit expiry across counter frequencies / 카운터 주파수별 안전 IPC 만료

On stock QEMU 6.2, the ordinary sender published a valid successor while its predecessor expired. At **10 kHz**, FIFO and RR each placed the publication and the protected expiry decision in the same 100 µs counter bin. The queue already held the new frame. The controller expired the old permit, lowered the virtual output and skipped committing the successor. At the **62.5 MHz reference frequency**, all four new development boots placed the decision after the deadline. The reference-frequency equality gate is open. [Experiment and frozen controls #514](https://github.com/Romanof123/JNOX/issues/514) · [Release criterion #401](https://github.com/Romanof123/JNOX/issues/401) · [Earlier exact-C results](https://github.com/Romanof123/JNOX/pull/477)

## Measurement

`D` is the issue time of the accepted generation-1 sequence-3 frame plus 20 ms at the frequency read by the guest. `B` and `A` are the protected counter samples bracketing successful publication of sequence 4 from the normal loan. `C` is the protected opening CHECK operand. A single tick for publication and expiry requires `B = A = C = D`. A bracket spanning D leaves the store time ambiguous. The journal records which operation came first even when their counter values match. [Public workload source](https://github.com/Romanof123/JNOX/tree/7c9a0d75a9d5a55d9402f1017a762793529e4212/examples/native-safety-channel)

The table shows signed **counter ticks relative to D** on the unmodified `arrival-same` calendar. The counts for each instruction-clock row were reproduced from a separate build and package cache. The default-clock row is the first pair of completed development captures.

| CPU counter | Virtual clock | Tick width | FIFO publication [B−D, A−D] | FIFO C−D | RR publication [B−D, A−D] | RR C−D |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 62.5 MHz | instruction | 16 ns | [286, 418] | +813 | [405, 537] | +956 |
| 1 MHz | instruction | 1 µs | [4, 6] | +13 | [5, 7] | +13 |
| 100 kHz | instruction | 10 µs | [0, 0] | +1 | [0, 0] | +1 |
| 10 kHz | instruction | 100 µs | [0, 0] | 0 | [0, 0] | 0 |
| 62.5 MHz | default | 16 ns | [4139, 4404] | +12096 | [6297, 6603] | +15512 |

In the 10 kHz equality runs, sequence 3 had issue tick 766 and `D = 966`. Handle 16 held a CRC-valid 44-byte sequence-4 frame. At the protected check, the queue depth was one. In two additional calendars the same role ELFs scheduled publication 1 ms earlier or later. Both policies measured publication at D−10 with the frame present and D+10 with the queue empty, respectively. In all four controls the actual CHECK read D. The receiver subsequently consumed the frame and returned its loan. Every one of the 22 boots ended with the old permit fault latched and a zero device readback.

The independent team reran both policies at all four frequencies under instruction counting (8 boots) and read the developer's 14 captures separately. The frequency was cross-checked against the guest timer, kernel journal and roles' retained state. The 20 ms validity and 10 ms RR quantum scale with the actual counter frequency. The guest kernel and all three applications were built from the linked public commit. The FIFO kernel stayed identical across frequencies within each build. The RR packages encode their frequency-specific quantum. Each boot retained 167 protected journal entries with zero drops. The separate general-scheduler stream reported 229–244 dropped entries. The independent decoder rejected a changed UART timestamp and a falsified frequency in the launch and output when they disagreed with the original runtime state. [Independent comparison and negative controls](independent/README.md)

The first development setup completed a package build but failed to reopen its manifest on the Windows-mounted scratch path before a guest started. A temporary-memory source path was unavailable to the next WSL session. The measured runs used the pinned, byte-checked worktree on D. Its Git configuration ignores the Windows mount's synthesized executable bits. Functional-safety approval, physical timing, and the deferred 1 ms admission gate remain separate. [1 ms work #389](https://github.com/Romanof123/JNOX/issues/389)

## Reproduce

Use Linux or WSL, Python 3.10+, QEMU 6.2, Clang, LLD, AArch64 GNU binutils and Rust 1.95.0 with both `aarch64-unknown-none` and `aarch64-unknown-none-softfloat`. Start in the JNOX checkout containing this runner. Use a new output directory for each boot. Build and execute one guest at a time.

```sh
bench="$PWD/verification/permit-counter-profile"
work=$(mktemp -d)
git init -q "$work/guest"
git -C "$work/guest" fetch --depth=1 https://github.com/Romanof123/JNOX.git 7c9a0d75a9d5a55d9402f1017a762793529e4212
git -C "$work/guest" checkout -q --detach FETCH_HEAD
export RUSTUP_TOOLCHAIN=1.95.0 PYTHONDONTWRITEBYTECODE=1
python3 "$bench/run.py" --source "$work/guest" --packages "$work/packages" \
    --out "$work/fifo-10k" --policy fifo --hz 10000 --clock count0
python3 "$bench/check.py" --run "$work/fifo-10k" --self-test
```

Use `--policy rr` for round-robin. Use `--hz 62500000 --clock default` for the reference default-clock control. The CPU model is configured before reset. The runner saves the original UART, QEMU arguments, tool and image identities, full guest memory and a separate eight-byte read of the linked virtual output after all roles exit.

The [per-boot ledger](evidence/results.json) lists operand values, handles, losses and hashes. The [public capture packet](evidence/uart-readback.zip) contains the paired UART, device readback, launch, manifest and original receipt for each boot. Verify its internal checksums and replay a capture as follows. Fresh `--run` validation additionally cross-checks the ELF and captured RAM.

```sh
unzip -q "$bench/evidence/uart-readback.zip" -d "$work/packet"
(cd "$work/packet" && sha256sum -c SHA256SUMS)
capture="$work/packet/independent/count0-rr-10000"
python3 "$bench/check.py" --uart "$capture/uart.bin" --readback "$capture/enable.bin" \
    --hz 10000 --clock count0 --policy rr --self-test
```

## 판정과 적용 범위

10 kHz에서는 FIFO와 RR 모두 실제 게시 구간의 처음과 끝, 보호 판정, 기존 허가 만료가 966틱이었다. 기록 순서는 게시 후 판정이다. 틱 하나가 100 µs이므로 두 연산 사이의 물리 지연은 이 결과로 정할 수 없다. 100 kHz에서는 게시가 만료 틱에 끝났고 판정은 한 틱 늦었다. 62.5 MHz는 위 표의 실제 편차로 남긴다.

개발 14회와 독립 재빌드 8회에 모두 정상 권한의 송신자·제어기·감독자 앱을 사용했다. 22회 모두 유효한 순번 4를 전달했지만 만료된 순번 3의 고장을 유지하고 최종 출력을 껐다. 1 ms 앞뒤 대조군에서는 판정 시점의 큐에 프레임이 있는 경우와 비어 있는 경우를 모두 확인했다. #514는 가상 주파수 비교 근거이며 기존 62.5 MHz 출시 판정은 #401에서 계속 추적한다.
