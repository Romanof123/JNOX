# Historical two-core permit workload at 62.5 MHz

All eight before/after controls met the protected queue, expiry and output criteria for FIFO and RR in both QEMU clock profiles. All twelve completed boots recorded the original sender, controller and supervisor exit statuses 71, 72 and 73. The four unchanged same-arrival calendars produced four distinct timing observations and zero exact deadline matches. The twelve runs and one earlier incomplete capture are in the developer evidence packet. [Workload and roles](https://github.com/Romanof123/JNOX/tree/7c9a0d75a9d5a55d9402f1017a762793529e4212/examples/native-safety-channel) · [System workload](https://github.com/Romanof123/JNOX/issues/518) · [Exact deadline](https://github.com/Romanof123/JNOX/issues/401)

## Protected measurements

B and A bracket the producer’s ordinary successful publication. C is the controller’s clock sample inside the protected opening CHECK. D is the previously accepted sequence-3 issue time plus 1,250,000 ticks (20 ms). One tick at 62.5 MHz is 16 ns. The head column gives the queue contents at C under the same transaction. Absolute values and readback bounds are in `portable/developer-results.json`.

| TCG clock | Scheduler | Arrival | B − D | A − D | C − D | Opening head |
| --- | --- | --- | ---: | ---: | ---: | --- |
| Counted | FIFO | Before | −61,861 | −61,727 | +146 | Handle 16, 44 bytes |
| Counted | FIFO | After | +62,702 | +62,835 | +145 | Empty |
| Counted | RR | Before | −61,860 | −61,726 | +153 | Handle 16, 44 bytes |
| Counted | RR | After | +62,702 | +62,835 | +152 | Empty |
| Default | FIFO | Before | −52,026 | −50,878 | +7,482 | Handle 16, 44 bytes |
| Default | FIFO | After | +67,288 | +68,450 | +3,383 | Empty |
| Default | RR | Before | −50,916 | −49,523 | +7,758 | Handle 16, 44 bytes |
| Default | RR | After | +67,403 | +68,513 | +4,231 | Empty |
| Counted | FIFO | Same | +202 | +451 | +686 | Handle 16, 44 bytes |
| Counted | RR | Same | +202 | +454 | +697 | Handle 16, 44 bytes |
| Default | FIFO | Same | +17,907 | +20,210 | +13,943 | Empty |
| Default | RR | Same | +11,083 | +12,751 | +13,209 | Handle 16, 44 bytes |

CPU1 executed the ordinary sender’s write acquisition and publication. CPU0 executed the controller’s opening CHECK, receive and release, and the supervisor observed the previously accepted and enabled sequence 3. The verifier joins each operation to its executing CPU, ELF-linked RAM journals, grant handle, address-space identifier and change in queue occupancy. The producer bytes, receiver’s private 44 bytes and protected receive snapshot match. The sequence-4 payload passes its CRC and freshness checks. The controller rejected it after identifying expiry of the original sequence 3. The prior identity remained in the supervisor’s terminal record.

Each run recorded a real rise followed by a fall on CPU0’s emulated ENABLE word. The driver records the previous value, performs a sequentially consistent swap, executes its barrier and loads the word before taking the second time sample. Independent QMP reads of this word and the complete final RAM image agree on zero. From C through the readback bound, 10–11 counter ticks elapsed in the counted runs and 1,365–2,384 ticks in default multi-threaded TCG. These are measurements from these particular virtual-machine runs. Each completed run records four complete ordinary page transfers and 16 PTE changes, with the sender’s write leaf removed on publish, the receiver’s read-only leaf installed on receive and all three role apertures clear at terminal shutdown.

The protected safety journal retained 167 entries per run. The cross-core ownership journal retained 18 entries including CPU0 cleanup for both endpoints. The safety, mapping and cross-core ownership journals each reported zero drops. The separate 128-entry fixed-scheduler diagnostic ring reported 188–194 dropped entries per run. Its UART lines provide partial scheduling history. The acceptance decisions use the protected and grant journals, private process pages and device readback.

The first counted FIFO-before attempt stopped after 15 wall-clock seconds while UART was printing scheduler detail to a shared-filesystem file. That capture contains the expiry and fall but lacks terminal exit lines and is retained as incomplete. All twelve matrix boots used a temporary Linux-memory UART file, a 75-second ceiling and the same calendar and guest image for the corresponding profile. The first batch parser did not resolve compiler-suffixed Rust journal symbols. The corrected offline parser verifies the preserved raw captures without rerunning the guest. The optional safety watchdog was disabled in the admitted workload. These runs cover normal device inhibition on permit expiry. Independent terminal hardware-error evidence is a separate result.

## Source and replay

The patch applies directly to `7c9a0d75a9d5a55d9402f1017a762793529e4212`. It carries the startup, pinned dispatch and loan work derived from `794c222fc39bbfd86b8c64009130770c6c4b270e`, and the historical adapters in `DESIGN.md`. Source file hashes are in `portable/source.json`. All three original Rust role sources and SDK files remain at the historical revision. Different build directories can change Rust panic-location strings in reproduced ELFs.

The ZIP contains the three ELFs, all six distinct package kernels through their run copies, complete captured kernel RAM spans, UART and the two vCPU register sets. SHA256SUMS covers each archived payload. The archived launch and package JSON use relative paths for local inputs and temporary QMP sockets. The small completion receipts refer to those normalized metadata hashes. The original local receipt hashes are retained in `portable/original-capture-sha256.json`. Every guest binary, memory dump, direct word read and UART byte stream is unchanged.

After extraction, Linux with Python 3 and GNU AArch64 binutils can replay all captures offline without invoking QEMU or compiling. Run from the extraction directory.

```sh
sha256sum -c SHA256SUMS
python3 -B verify-packet.py
```

Fresh runs additionally need the historical Rust SDK’s dependencies, Rust toolchain 1.95.0 with `aarch64-unknown-none`, Cargo’s cached dependencies, GNU AArch64 binutils and QEMU AArch64 with the stated Cortex-A72 counter rate. Set `PERMIT_OUT` to an unused location to keep the evidence. The package builder preserves ordinary priorities 7/6/4, the single loan route 0→1, both original synchronous supervisor routes, and RR’s 625,000-tick quantum. Hardware counter frequency is read by the guest. Default TCG uses two host vCPU threads. Counted TCG runs both guest CPUs on one host thread and uses `-icount shift=0,align=off,sleep=off`.

```sh
git clone --no-checkout https://github.com/Romanof123/JNOX.git source
git -C source fetch origin 7c9a0d75a9d5a55d9402f1017a762793529e4212
git -C source checkout --detach 7c9a0d75a9d5a55d9402f1017a762793529e4212
git -C source apply --check ../portable/permit-cross-core.patch
git -C source apply ../portable/permit-cross-core.patch
python3 -B check-admission.py
PERMIT_OUT="$PWD/fresh" bash run-matrix.sh repeat
python3 -B score-matrix.py fresh --label repeat --result fresh/results.json
```

## 한국어 요약

62.5 MHz의 두 CPU에서 원본 Rust 송신자·제어기·감독자를 실행했다. FIFO와 RR 각각에서 기본 멀티스레드 TCG와 명령어 계수 TCG를 검증했다. 만료 전 게시한 네 경우의 CHECK에서는 핸들 16과 44바이트가 보였고, 만료 후 게시한 네 경우의 CHECK에서는 큐가 비어 있었다. 모든 경우에서 CPU0은 이전에 허가된 순번 3의 만료를 처리했고, 가상 ENABLE의 실제 1→0 변화와 최종 0을 확인했다. 동일 시각을 요청한 네 경우에서 게시 구간 양 끝, CHECK 시각, 이전 허가의 만료 시각이 모두 같은 사례는 없었다. 보호·매핑·소유권 기록은 모두 보존됐고 고정 스케줄러의 별도 진단 버퍼에는 누락이 있었다. 전체 결과는 에뮬레이터에서 측정한 값이다.
