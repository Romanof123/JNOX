# Native safety permit across two virtual CPUs / 두 가상 코어의 안전 허가 채널

The sender runs on CPU1. The controller and supervisor run on CPU0. A 44-byte permit travels in a loaned page between the original Rust user processes. Sequence 3 enables a virtual output. When that permit expires, the controller must identify sequence 3, lower the output and keep it low even if a valid sequence 4 is already waiting. The system requirement and the device readback are tracked under REQ-019, VER-019 and EVD-311. [System issue #518](https://github.com/Romanof123/JNOX/issues/518) · [Design and ownership](design.en-ko.md) · [Independent acceptance criteria](acceptance.en-ko.md)

CPU1의 송신 앱은 44바이트 허가 프레임을 게시하고 CPU0의 제어 앱은 기존 허가의 만료를 검사한다. 정상적인 다음 프레임이 큐에 있어도 만료된 순번 3의 고장을 먼저 기록하고 가상 장치 출력을 0으로 내린다. [원래 채널과 세 앱](https://github.com/Romanof123/JNOX/pull/388) · [일반 페이지 대여의 두 코어 구현](../native-pinned-producer/README.md)

The follow-up checks cover two parts of the safety channel. The host test compiles the pinned Rust receiver and checks its response to every one- and two-bit change in a valid successor. The two-core test records the instruction that publishes the next grant, the controller's expiry decision and the final device output. [Receiver integrity / 수신기 무결성](integrity/README.md) · [Queue publication and expiry / 실제 게시와 만료](publication/README.en-ko.md) · [Independent replay / 독립 검증](publication/independent/REPORT.md)

On the ordinary multi-threaded QEMU clock, a nonstopping observer recorded the same CPU1 publication in a 50 ns interval under FIFO and a 40 ns interval under RR. On FIFO the queue was empty at expiry. On RR it already held the new permit. [Measurements, source and replay / 연속 실행 측정](ordinary-clock/README.md)

## Run the original three applications / 기존 앱 세 개 실행

The tested source is commit `2e3727aae3fa417148dd12a43e902969cb3c3462`, tree `b82eb40b72076635947411fab080e08e432b4a35`. Its parent is the protected-channel revision `7c9a0d75a9d5a55d9402f1017a762793529e4212`. All three applications and their SDK retain their original source. The published commit contains the runtime, original applications and packager together. The ordinary main-branch loan example has its own workload and hashes. [Browse the tested kernel, apps and SDK](https://github.com/Romanof123/JNOX/tree/2e3727aae3fa417148dd12a43e902969cb3c3462) · [Source digests](evidence/source.json)

On Linux or WSL, start in a JNOX clone. Use Rust 1.95.0 with both bare-metal AArch64 targets, the repository's native SDK build tools and QEMU 6.2. The commands below run the FIFO case in which the next permit arrives before expiry. The program prints role exits in its terminal UART trace and then parks. Press Ctrl+C after recording all three exits.

```sh
set -eu
work=$(mktemp -d)
git fetch origin workload/arm64-cross-core-permit-518
git worktree add --detach "$work/source" 2e3727aae3fa417148dd12a43e902969cb3c3462
cd "$work/source"
export RUSTUP_TOOLCHAIN=1.95.0 CARGO_BUILD_JOBS=1
for role in sender receiver supervisor; do
    sh sdk/native-aarch64/build-rust.sh \
        "examples/native-safety-channel/$role/Cargo.toml" "$work/$role.elf"
done
arrival=arrival-before
python3 tools/build_native_el0.py --out "$work/package" --board virt --policy fifo \
    --elf "$work/sender.elf" --peer-elf "$work/receiver.elf" --peer-elf "$work/supervisor.elf" \
    --arg "$arrival" --peer-arg "$arrival" --peer2-arg "$arrival" \
    --priority 7 --peer-priority 6 --peer-priority 4 --ipc-route 2:0 --ipc-route 2:1 \
    --loan-route 0:1 --safety-channel --safety-boundary --cross-core-loan
qemu-system-aarch64 -machine virt-6.2,gic-version=2,secure=off,virtualization=off \
    -cpu cortex-a72,cntfrq=62500000 -smp 2 -m 128M -accel tcg,thread=single \
    -icount shift=0,align=off,sleep=off -nodefaults -no-reboot \
    -display none -monitor none -serial stdio -kernel "$work/package/kernel.elf"
```

For late arrival, use `arrival-after` for all three roles and a fresh package directory. For RR use `--policy rr --quantum-ticks 625000`. The default-clock runs use `-accel tcg,thread=multi` and omit `-icount`. An ordinary one-CPU control uses a separate package with the cross-core flag omitted. The protected profiles admit only the declared IPC and loan routes. [Package admission checks](evidence/package-admission.json)

각 앱은 같은 도착 시나리오 인자를 받는다. 출력값과 종료 코드 외에도 고장 시점의 실제 큐 선두, 안전 프레임의 CRC, 페이지 권한, 게시·검사 CPU를 대조한다. 실물 장치, 출력 소유 코어 자체의 정지, 제품별 최악 응답시간과 안전 승인은 별도로 평가한다.

## Development measurements / 개발 측정

Eight cold boots covered FIFO/RR, both QEMU clocks and early/late arrivals. The controller observed handle 16 of length 44 in all four early cases and an empty queue in all four late cases. In each run the accepted sequence 3 had enabled the output. The controller detected its expiry, the device went from one to zero, the valid sequence 4 remained inhibited, and the original apps exited with 71, 72 and 73. Every run retained its protected, page-transition and cross-core loan records. The general scheduling trace dropped entries. The archive records those counts separately. [Per-boot measurements](evidence/development.json)

Four additional runs requested the same nominal arrival tick. B and A are counter samples before and after the real publication, C is the counter operand of the protected expiry check, and D is the accepted prior issue time plus 20 ms. All deltas below are signed counter ticks at 62.5 MHz. A tick is 16 ns. All four runs retained the expiry and low output. None recorded B = A = C = D. The product timing and single-tick criteria remain open. [Exact-arrival issue #401](https://github.com/Romanof123/JNOX/issues/401)

| QEMU clock | Policy | B − D | A − D | C − D | Head at CHECK |
| --- | --- | ---: | ---: | ---: | --- |
| Counted | FIFO | +202 | +451 | +686 | 16 / 44 |
| Counted | RR | +202 | +454 | +697 | 16 / 44 |
| Default | FIFO | +17,907 | +20,210 | +13,943 | Empty |
| Default | RR | +11,083 | +12,751 | +13,209 | 16 / 44 |

개발팀의 전·후 도착 시험 8회에서 허가 만료 시점의 큐와 실제 장치 출력이 일치했다. 같은 틱을 목표로 한 추가 4회에서도 만료된 허가는 차단됐고, 게시와 만료 검사가 같은 16 ns 틱에 일어났다는 조건은 달성하지 못했다. 독립 판정에는 새로 빌드한 이미지와 별도의 콜드 부팅을 사용한다.

[Developer report / 개발 보고서](evidence/development.en-ko.md) · [Developer evidence and replay / 개발 시험 원본과 재현](evidence/development.zip)

Development packet SHA-256 `f42c966a86d8aa0ac7795e9addc7a32312ecc122f47767d07bf6f557be9e5960`. With Python 3 and GNU AArch64 binutils on the path, extract the packet and run `python3 -B verify-packet.py`. It checks the file hashes, raw observations, 12 completed boots and the incomplete first capture.

## Independent verification / 독립 검증

An independent build completed eight two-CPU controls and both ordinary one-CPU controls. FIFO and RR each placed the successful publication strictly on the requested side of the real CHECK under both clocks. The sender and receiver copies, frame CRC, protected snapshot, MPIDR and virtual output agreed. An independent observer also examined the writer revoke and read-only installation at their actual TLB barriers on the same physical page. A separate debugger-injected lookup failure on CPU1 led a responsive CPU0 to lower the enabled virtual output from one to zero and report fault 34. The ten ordinary boots and two supplemental boots replay from the archive. Three incomplete debugger runs and the first RR assessor failures remain available.

독립 빌드에서도 CPU1의 실제 게시와 CPU0의 검사·수신을 연결했다. 두 코어의 전·후 도착 8회와 한 코어 대조군 2회가 통과했다. 별도의 가상 매핑 오류 시험에서는 CPU0이 실제 출력값 1을 0으로 내린 뒤 오류 34로 정지했다. 원래 안정성 조건에서 CPU0 자체가 멈추는 상황 및 실물 하드웨어에서의 반응 시간은 열린 항목이다.

[Independent report / 독립 보고서](evidence/independent.en-ko.md) · [Independent measurements / 측정값](evidence/independent.json) · [Full independent archive / 독립 원본·재현](evidence/independent.zip)

Independent ZIP SHA-256 `d0127243bb879dcc88118869841814409f8d6443a44e401987da54a7c44aafdc`. Extract it and run `python3 -B replay.py` from its root.

The six counted developer ELFs include a 506-iteration clear loop before ring publication. Under the specified clock, that loop bounds A−B to at least 94 ticks. The observed brackets spanned 133–252 ticks. This explains why repeating the same calendar cannot produce an exact tick on the frozen path. Default MTTCG and real hardware use different timing. 같은 계수 시계의 여섯 커널에서 실제 명령어와 UART를 대조해 하한을 구했다. [Linked-code analysis / 기계어 하한과 관측 한계](counter/analysis.en-ko.md) · [Six-image replay / 6개 이미지별 결과](counter/observed.json)
