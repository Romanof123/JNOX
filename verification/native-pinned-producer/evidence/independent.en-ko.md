# Independent #520 native cross-core verification / 독립 검증

Nine selected cold boots passed on QEMU 6.2.0, AArch64 virt-6.2, Cortex-A72, GICv2 and 128 MiB RAM. The independent checkout was clean at commit `794c222fc39bbfd86b8c64009130770c6c4b270e`, tree `5a79c8734927fd29a81959ca636135ca5bcefb17`. The frozen criteria preceded candidate inspection. The packet retains the separate Rust role and kernel ELFs, build manifests, raw UART, GDB/QMP observations, failure receipts, digests and the offline checker.

QEMU에서 선택한 콜드 부팅 9건이 통과했다. FIFO·RR 모두 CPU1 생산자와 CPU0 수신자가 각각 EL0에서 실행되고 각자의 SVC에서 복귀했다. 두 CPU가 동시에 EL0에 있는 정지 화면을 각 정책에서 확보했다. 이 결과는 지정한 가상 기계의 일반 loan 경로에 해당한다. 실제 하드웨어 시각, 제품 안전 및 별도 permit 시나리오에는 각자의 증거가 필요하다.

| Policy | Execution | First grant | Default, 1 CPU | Guarded, CPU1 absent | Withheld CPU1 ACK |
| --- | --- | --- | --- | --- | --- |
| FIFO | PASS | PASS | PASS | PASS | PASS |
| RR | PASS | PASS | PASS | PASS | Same startup path covered by FIFO |

## Actual execution / 실제 명령 실행

The observer selected the two QEMU GDB threads and matched their CPU numbers to QMP affinity. Both were at EL0 PC 0x400000 at the same all-vCPU stop. CPU0's TTBR0 was 0x2000040656000 (reader ASID 2), CPU1's 0x1000040241000 (producer ASID 1). The complete executable segments in physical memory matched the designated ELF on each CPU. The two virtual user stacks had the same SP, 0x1010fc0, with different underlying physical pages. The private user text was read-only/executable, the stack writable/execute-never. FIFO used the default guest clock and single-threaded TCG for this execution trace. RR used the default clock and multithreaded TCG. Both grant watchpoint runs used multithreaded TCG. The observer single-stepped instructions on each selected vCPU. Diagnostic breakpoint stops and steps affect scheduling and supply no timing measurement.

| vCPU | Actual SVC / x8 | Saved EL1 frame | EL0 return PC | PC after executing returned instruction |
| --- | --- | --- | --- | --- |
| CPU0 reader | 0x40030c / 35 | 0x40e974f0 | 0x400310 | 0x400314 |
| CPU1 producer | 0x400c40 / 33 | 0x40e8aca0 | 0x400c44 | 0x400c48 |

On both policies, each SVC hit its CPU's EL1h lower-AArch64 synchronous vector, VBAR_EL1+0x400, with ESR_EL1 0x56004a01. The observer read the 832-byte protected native frame through the guest virtual address and through its independent physical page walk. The 31 saved GPRs, SPSR, ELR and SP_EL0 agreed with the actual caller and exception. Each frame was within its own disjoint EL1 stack. At the return, the observer checked the caller's TTBR0, private stack and ELF bytes, then stepped the first resumed instruction.

CPU0의 SVC 35와 CPU1의 SVC 33에 대해 EL1 동기 예외 진입, 서로 다른 커널 스택의 832바이트 저장 프레임, 원래 EL0 복귀 PC와 그 다음 실제 명령 실행을 모두 확인했다. 프레임의 레지스터 31개를 호출 직전 값과 대조했다.

## First cross-core transfer / 첫 코어 간 전달

For each policy, four real PTE transitions followed the writer-map, writer-revoke, reader-map, reader-revoke sequence. Both role roots were walked from the actual TTBR0 measurements. The third role's corresponding leaf remained zero. The observer stepped the targeted TLBI VAE1IS with the correct ASID/VA, DSB ISHST, DSB ISH and ISB at each transition. CPU1's actual EL0 STRB changed the backing byte from 0 to 17. After the writer mapping was revoked, CPU0 received the same physical page with EL0 read-only and execute-never permission. Its actual EL0 LDRB returned 17. The full page contained the expected first eight bytes `11 14 17 1a 1d 20 23 26` in hex and 4,088 zero bytes. The reader's own result in physical RAM held handle 4, VA 0x01600000, length 8, sum 220. After release neither role exposed the page.

실제 CPU1 저장과 CPU0 읽기에서 같은 물리 페이지의 첫 바이트 17을 관측했다. 송신자의 쓰기 매핑이 해제된 뒤에 수신자 읽기 전용 매핑이 나타났고 반납 뒤에는 양쪽 매핑이 모두 해제됐다. 수신자 메모리에 남은 결과는 핸들 4, 길이 8, 합계 220이었다. 이 관측은 첫 일반 loan 한 건을 대상으로 한다.

## Controls and first attempts / 대조군 및 최초 시도

* The ordinary one-CPU FIFO and RR images entered the supplied EL0 ELF and printed exits 73/74/17. Their legacy fixed scheduling trace reported 37,552/33,033 dropped rows. The controls establish ordinary role completion.
* Each guarded image with one vCPU issued PSCI CPU_ON and received −2. It parked in EL1 before user admission, with a zero physical ACK. In a separate two-vCPU FIFO boot, CPU_ON succeeded, then the debugger resumed CPU0 alone. CPU0 reached the timeout park, CPU1 remained at the PSCI entry and physical ACK was zero.
* Initial FIFO observer runs retained a QEMU VBAR naming failure, a 100-second watchdog and an interval lacking a simultaneous sample. The first RR single-threaded observer run captured both exception/return paths, but its 320-stop window missed simultaneous user residency. That receipt remains FAIL. The recorded RR success used multithreaded TCG on the same independent ELF. The first absent-secondary captures watched the timeout park while the −2 path used a separate inline park. The first single-CPU observer attempted an RSP read with a pending QMP stop notification. The reruns selected the linked −2 parks and captured terminal CPU registers through QMP.
* All four independent kernel ELFs have identical kernel `.text` bytes to their corresponding development artifacts. The C producer and checksum ELFs also match exactly. The independently linked Rust reader differs at 12 of 1,907 executable words, all ADR/ADD address materialization. The reader embeds the absolute SDK loan.rs source path from each checkout. The packaged kernel includes the actual reader ELF. Packet SHA-256 values identify the images exercised.

CPU1이 없는 경우 두 정책 모두 PSCI −2와 물리 ACK 0을 확인했다. 별도 FIFO 실험에서 CPU_ON 성공 뒤 CPU1을 보류하자 CPU0이 시간 초과로 정지했다. 초기 관측 도구의 실패와 RR 동시 관측 누락도 원본 그대로 보존했다. 독립 빌드의 커널 실행 코드와 C 앱은 개발 빌드와 일치했다. Rust 수신기 ELF에는 체크아웃별 절대 경로와 이에 따른 주소 차이가 남는다.

## Replay / 재검사

In the extracted packet run `sha256sum -c SHA256SUMS` and `python3 -B replay.py`. The nine checks use the recorded physical observations and matching ELFs. `selected.json` identifies every accepted receipt. `runs/` also retains the failed attempts. For fresh boots, the supplied ELFs can be used directly through `case.py` on Linux/WSL with QEMU 6.2 and GNU AArch64 binutils. Start a new attempt directory name on each execution.

```sh
python3 -B case.py my-fifo execution-fifo
python3 -B case.py my-rr execution-rr --clock parallel
python3 -B case.py my-fifo-grant grant-fifo --execution my-fifo --clock parallel
python3 -B case.py my-rr-grant grant-rr --execution my-rr --clock parallel
python3 -B case.py my-controls single-fifo single-rr absent-fifo absent-rr withheld-fifo
```

For a source rebuild use a fresh directory, copy the packet's Python files there, and place a clean JNOX checkout of the recorded tree in `source/`. Run `python3 -B build.py` with Rust 1.95.0, both bare AArch64 targets and Clang/LLD available. The script verifies the source and parent trees and creates a new `build/`. The observed public source tree is available at [JNOX source](https://github.com/Romanof123/JNOX/tree/7e43bf08e00ecf218770ce5a1b2d1ee7b8e44632).
