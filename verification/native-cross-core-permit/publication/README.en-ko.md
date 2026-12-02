# Measuring the sequence-4 publication store / 순번 4 게시 명령의 시각

In two debugger-observed boots, the sender on CPU1 published handle 16 after the prior permit had expired. CPU0 checked that permit 286 ticks after publication under FIFO and 254 ticks after publication under RR. The check found the valid 44-byte sequence 4 queued, latched the expiry of sequence 3 and lowered the enabled virtual output. Neither boot met P = C = D. [Original acceptance](https://github.com/Romanof123/JNOX/issues/401) · [Measured results](measured.json)

| Policy | Store bracket, virtual ns | Store tick P | Opening CHECK tick C | Seq3 expiry D | P − D | C − D |
|---|---:|---:|---:|---:|---:|---:|
| FIFO | 290,011,189–290,011,190 | 18,125,699 | 18,125,985 | 18,125,214 | +485 | +771 |
| RR | 290,011,953–290,011,954 | 18,125,747 | 18,126,001 | 18,125,219 | +528 | +782 |

## What was measured

The guest uses the frozen original sender, controller and supervisor, two Cortex-A72 CPUs, the 62,500,000 Hz counter and single-thread TCG with shift zero. The exact linked images came from the existing development archive. It contains the checked kernels and prior ordinary runs. The guest source commit is `2e3727aae3fa417148dd12a43e902969cb3c3462`, tree `b82eb40b72076635947411fab080e08e432b4a35`, based on `7c9a0d75a9d5a55d9402f1017a762793529e4212`. [Frozen workload](https://github.com/Romanof123/JNOX/tree/2e3727aae3fa417148dd12a43e902969cb3c3462) · [Archive and SHA-256](https://github.com/Romanof123/JNOX/blob/a05fed7d19234152e9afad3d87d41795b022ba06/verification/native-cross-core-permit/README.md)

1. A debugger watchpoint on the thirteenth mapping record identifies the seq4 writer acquisition. From stopped guest memory the observer read three successful protected commits, the last identifying generation 1, sequence 3 and its issue time. The emulated enable word was 1. The previous issue plus 1,250,000 ticks gives D.
2. At the linked publication, the GDB stop identifies CPU1 at EL1. The FIFO store PC is `0x402061b8`, the RR store PC is `0x402061bc`. Both execute `STLR X8,[X10]` with X8 = 4 and X10 = `0x4022eb50`, the linked channel's tail. The actual head and tail were both 3. Ring cell 1 contained handle 16 and the slot recorded published state 2, slot 0, handle 16 and length 44. Physical page `0x4026f000` held the CRC-valid sequence 4. Stepping that single CPU1 instruction advanced the PC by four bytes and the tail readback became 4.
3. A separate CPU0 step brackets the actual `MRS X23,CNTPCT_EL0` for controller PID1, SVC60, opening command 1. The following instructions pass X23 to `check_at`. The measured X23 agrees with the protected UART fault and decision. In both boots, the decision observed handle 16/44 and the subsequent protected receive snapshot matched the complete original frame. Exactly three permits committed. The directly captured terminal output was zero and the three processes exited 71, 72 and 73. Both protected journals reported zero dropped rows. The separate fixed-scheduler trace dropped 188 entries in each run. [FIFO raw observations](fifo-01/) · [RR raw observations](rr-01/)

The unmodified QEMU executable has SHA-256 `0a63468782d096485932acf6aa0a69d358b3e3a6f68f655e960e9f5e3fc578d8`. The host loads a small C plugin which adds a read-only QMP-accessible property. Its getter calls `qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)`, the accessor QEMU uses to implement the Arm counter. The plugin installs no guest callbacks or clock setter. The protocol records two identical ns samples at each debugger stop while QMP reports the VM paused. The monitored STLR and MRS each advanced this clock by exactly 1 ns. Dividing both ns endpoints by 16 with integer truncation gave a single tick in each of these four intervals. Each CPU0 result agreed with its corresponding architectural X23. Replay retains two adjacent tick values whenever a 1 ns interval crosses a tick edge. [Clock getter](virtual_clock.c) · [QEMU timer definition](https://github.com/qemu/qemu/blob/v6.2.0/include/qemu/timer.h) · [Arm counter implementation](https://github.com/qemu/qemu/blob/v6.2.0/target/arm/helper.c#L2275-L2280)

The debugger stops and single-step operations changed the schedule. Ordinary nominal-same C − D was +686 FIFO and +697 RR. Each instrumented opening CHECK occurred 85 ticks later, relative to its deadline. The earlier ordinary captures only bracketed P. Their exact P ticks remain unknown. The new readings apply to these two instrumented boots. The ordinary MTTCG and physical-board equality claim remains open. [Original measured brackets](https://github.com/Romanof123/JNOX/blob/a05fed7d19234152e9afad3d87d41795b022ba06/verification/native-cross-core-permit/counter/analysis.en-ko.md) · [Conditions registered before launch](acceptance.md)

## Replay and repeat

Offline replay uses only Python's standard library on Linux or Windows. It reconstructs the results from GDB and QMP request/reply records, the original guest UART and the directly dumped physical word. The compact JSON capture supplies the launch identities. The decoder uses the independently fixed ELF layout, actual stopped registers and measured memory in the protocol. The CPU-inventory summary includes the separately queried affinity values. QMP event timestamps record host time and take no part in the calculation.

```sh
python3 -B replay.py fifo-01 rr-01
python3 -B controls.py fifo-01 rr-01
```

The negative controls modify copies of the captured observations. Sixteen modifications were rejected under each policy, including an unchanged tail, wrong PC/core, damaged frame CRC, forged P at D, changed opening counter, wrong clock and terminal high. Independent review identified five gaps in the first scorer. The revised scorer verifies the plugin hash, checks every breakpoint/watchpoint acknowledgement and its active address at each continue stop, verifies all three frozen role hashes, checks the actual opening SVC60 return and requires all three terminal loan slots to be free. Both the developer and independent scorers rejected all 16 developer and nine independent controls on each policy. Both retained the two endpoints for the separate 31–32 ns tick-edge control. [Developer control results](controls.json)

A fresh capture needs Linux/WSL, GNU AArch64 binutils and the pinned QEMU 6.2 Debian/Ubuntu executable with its exported private QOM functions. Extract the public development archive, SHA-256 `f42c966a86d8aa0ac7795e9addc7a32312ecc122f47767d07bf6f557be9e5960`, into a separate directory and set `RUNS` to its `out/runs`. Build the host plugin locally. The archived shared library was built with Ubuntu GCC `11.4.0-1ubuntu1~22.04.3` on x86-64. The scorer pins its exact observed hash. Each invocation starts one 128 MiB guest, has a 90-second deadline and requires a new output directory. [Development archive](https://github.com/Romanof123/JNOX/blob/a05fed7d19234152e9afad3d87d41795b022ba06/verification/native-cross-core-permit/evidence/development.zip)

```sh
cc -std=c11 -Wall -Wextra -Werror -O2 -shared -fPIC virtual_clock.c -o virtual_clock.so
echo '566bcf18cf261652f4d3b495a73f1172e0f7add1eead37e99bff19c842c69a6c  virtual_clock.so' | sha256sum -c -
python3 -B observe.py --run "$RUNS/matrix-count0-fifo-arrival-same" --plugin virtual_clock.so --out fresh-fifo
python3 -B observe.py --run "$RUNS/matrix-count0-rr-arrival-same" --plugin virtual_clock.so --out fresh-rr
python3 -B replay.py fresh-fifo fresh-rr
```

## 한국어

고정된 두 코어 커널에서 CPU1이 실제로 `STLR` 한 명령을 수행하는 전후에 링 꼬리를 직접 읽었다. FIFO·RR 모두 꼬리가 3에서 4로 바뀌었고 게시 슬롯에는 핸들 16과 길이 44가 있었다. 실제 대여 페이지의 순번 4 프레임은 CRC를 통과했으며 제어기의 수신 스냅샷과 일치했다. CPU0에서는 이전 허가 만료를 평가하는 `MRS CNTPCT_EL0`를 한 명령 실행한 뒤 실제 피연산자 X23과 보호 로그를 대조했다.

게시와 검사 명령 각각의 전후에 정지된 QEMU의 가상 시계를 직접 읽었다. 네 구간 모두 폭이 1 ns였고 양 끝이 하나의 16 ns 틱에 들어왔다. 이전에 승인된 순번 3의 만료 시점 D를 기준으로 FIFO는 P가 485틱, C가 771틱 늦었다. RR은 각각 528틱, 782틱 늦었다. 두 경우 모두 정상 순번 4가 큐에서 기다리는 동안 제어기가 순번 3의 만료를 기록해 활성 출력을 0으로 내렸다.

관측을 위해 정지·한 단계 실행을 추가한 두 부팅에서 C는 기존 계수 시계 일반 부팅보다 D 기준 85틱씩 늦었다. 이 수치로 이전 실행의 P를 역산할 수 없다. 기본 MTTCG와 실보드의 정각 게시·검사·만료 일치는 계속 미검증이다. 오프라인 재검증과 변조 대조군에는 Python 표준 라이브러리만 필요하다.

독립 검토에서 첫 판정기가 놓친 다섯 가지 변조를 확인했다. 수정본은 관측기 해시, 중단점·감시점 설정의 성공과 실제 중단 주소, 원본 역할 ELF, 만료 서비스의 반환 상태 및 세 대여 슬롯의 최종 해제를 대조한다. 두 판정기 모두 FIFO와 RR에서 개발 측 16개와 독립 측 9개 대조군을 각각 거부했다.
