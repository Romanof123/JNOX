# Linux EL1 entry and early console / Linux EL1 진입과 초기 콘솔

**The unmodified Alpine Linux 6.18.65-0-virt kernel booted at EL1 under the JNOX EL2 host and emitted 54 early-console lines.** It stopped during interrupt controller initialization when it read guest IPA `0x08000004`, the GICv2 distributor's `GICD_TYPER` register. The host received the stage-2 fault and parked in EL2. Hosted PID 1 remains open. [Measured source](https://github.com/Romanof123/JNOX/commit/b8d8c85aaf91495295aed82fd579e00c7850b190) · [Inputs, register values and results](evidence/receipt.json) · [Linux guest issue](https://github.com/Romanof123/JNOX/issues/501)

**기존 Alpine Linux 6.18.65-0-virt 커널이 JNOX EL2 호스트 위에서 EL1으로 부팅해 초기 콘솔 54줄을 출력했다.** 인터럽트 컨트롤러를 초기화하면서 게스트 IPA `0x08000004`의 GICv2 배포기 `GICD_TYPER` 레지스터를 읽을 때 정지했다. 호스트가 2단계 주소 변환 예외를 받아 EL2에서 대기했다. 호스트 위에서 PID 1까지 부팅하는 작업은 남아 있다.

A fresh verifier single-stepped the host's return instruction into Linux and reconstructed the kernel version line from the guest's actual PL011 writes. 독립 검증자는 EL2 복귀 명령부터 Linux의 첫 명령까지 관측했고, 게스트가 PL011에 직접 쓴 문자로 커널 버전 줄을 복원했다. [Independent evidence and replay / 독립 검증과 재현](evidence/independent/README.md)

| Observation / 관측 | Result / 결과 |
| --- | --- |
| ELF host and Linux entry / 호스트·Linux 진입 | Hardware execution breakpoints stopped at the host's final `ERET` in EL2h and the first Linux instruction in EL1h. Guest PC was `0x40200000`, `x0=0x47e00000` held the DTB guest address, `x1`–`x3` were zero, DAIF was masked and the stage-1 MMU was off. / 호스트의 마지막 `ERET`와 Linux 첫 명령에서 각각 EL2h 및 EL1h를 관측했다. 게스트 DTB 주소, 인자, 인터럽트 마스크 및 MMU 초기 상태도 확인했다. |
| Loaded bytes / 실제 적재 내용 | With CPU0 stopped at the Linux entry, QMP copied all 36,306,944 Image bytes, 1,118,156 initramfs bytes and 1,521 DTB bytes from the relocated physical backing. Their SHA-256 digests matched all three source files. / Linux 첫 명령에서 CPU0을 정지한 뒤 재배치된 실제 메모리에서 세 파일 전체를 읽어 각각의 원본과 해시가 일치함을 확인했다. |
| Guest progress / 게스트 진행 | Linux's mediated PL011 output included its release, early console and the fresh DTB challenge on its kernel command line. Its last line selected `gic_handle_irq`. ESR `0x93810005` reported a read translation fault at guest IPA `0x08000004`. The run ended in EL2 before the regular `ttyAMA0` console, PID 1, its challenge response or a guest poweroff request. / Linux가 중계된 PL011로 버전, 초기 콘솔, 새 챌린지가 있는 부팅 인자를 출력했다. 마지막으로 `gic_handle_irq`를 선택한 뒤 해당 주소에서 읽기 변환 예외가 났다. 일반 직렬 콘솔과 PID 1, 챌린지 응답 및 종료 요청은 관측되지 않았다. |
| Direct Linux control / Linux 직접 부팅 | A separate one-CPU QEMU boot of the exact same Image and initramfs reached the real BusyBox PID 1. It identified `aarch64` and the release, hashed its own fresh challenge and powered Linux off. QEMU exited zero. / 동일한 두 바이너리의 별도 직접 부팅에서는 실제 BusyBox PID 1이 아키텍처와 버전을 확인하고 새 챌린지 해시를 계산한 뒤 정상 종료했다. |
| Native JNOX regression / 기존 JNOX 회귀 | The same source with the default host profile passed one direct and two hosted JNOX guest boots, two EL2 timer returns, the sensor memory checks, the stage-2 map check and all three image refusal controls. / 같은 소스의 기본 호스트 구성은 기존 JNOX 게스트 직접 부팅 한 번과 호스트 부팅 두 번, 타이머에 의한 복귀, 센서 메모리, 2단계 매핑 및 입력 거부 세 가지를 모두 통과했다. |

Two preceding observer runs stopped before Linux could emit a console line. The [first](https://github.com/Romanof123/JNOX/commit/56ddab55d15aba5d89224c93e403b3bc74fd26dc) looked up `SCTLR_EL1` under a name absent from QEMU 6.2's GDB XML. The [second](https://github.com/Romanof123/JNOX/commit/89d46e0ca49a789d6be9bd03b3651afeab89094b) reached the instruction and verified the complete payloads, then stopped because QEMU did not accept the debugger's detach command. The measured observer selects the nonsecure SCTLR alias, closes its debugger after collecting the entry state, then continues execution through QMP.

앞선 두 실행에서는 관측 도구가 Linux의 콘솔 출력 전 정지했다. 첫 실행은 QEMU가 제공하는 EL1 제어 레지스터 이름 차이에서 중단됐다. 두 번째는 Linux 첫 명령과 전체 입력 메모리를 확인한 뒤 디버거 분리 요청을 처리하지 못했다. 최종 시험은 해당 레지스터 이름을 확인하고 디버거를 닫은 뒤 QMP로 게스트를 재개했다.

## Reproduce / 재현

Use Linux or WSL, QEMU AArch64 TCG, `dtc`, LLVM tools, Python 3 and the Rust `aarch64-unknown-none-softfloat` target. Keep a checkout of the [pinned direct fixture](https://github.com/Romanof123/JNOX/tree/96021d78d39abfe55170eca5ca4891d9213ee318/verification/linux-guest) and the two original hash-checked Alpine APKs specified there. From the Linux host source checkout, select fresh working directories. The gate first runs the fixture's direct PID 1 control, then builds the opt-in host and runs the hosted trial. Run the default profile regression afterwards on the same source.

Linux 또는 WSL에서 QEMU AArch64 TCG, `dtc`, LLVM 도구, Python 3 및 위 Rust 타깃을 준비한다. 링크된 직접 부팅 시험 코드를 별도 체크아웃하고 안내된 두 원본 Alpine APK를 준비한다. 아래에서 폴더 경로를 지정하고 같은 소스로 순서대로 실행한다.

```sh
fixture=/path/to/direct-fixture/verification/linux-guest
intake=/path/to/pinned-apks
work=$(mktemp -d)
python3 "$fixture/baseline.py" prepare --intake "$intake" --out "$work/package"
python3 verification/linux-host-entry/verify.py --fixture "$fixture" \
  --package "$work/package" --out "$work/hosted"
python3 verification/native-hypervisor/verify.py "$work/native-default"
```

The local gate retains complete UART, launch commands, input hashes and register observations. Each hosted boot generates a fresh challenge and compiles its own guest-only device tree. Its memory map supplies 256 MiB to the guest, places the DTB at `0x47e00000`, the initramfs at `0x48000000` and describes the intended GICv2 hardware interface. The next implementation dependency is the virtual distributor and interrupt delivery. The measured checkpoint covers one emulated Cortex-A72. Physical timing and safety qualification require separate evidence.

로컬 게이트는 전체 직렬 출력, 실행 명령, 입력 해시와 레지스터 관측값을 보관한다. 호스트 부팅마다 새로운 챌린지를 만들고 게스트 전용 장치 트리를 컴파일한다. 게스트 RAM은 256 MiB이며 DTB는 `0x47e00000`, initramfs는 `0x48000000`에 둔다. 다음 구현 단계에는 가상 GIC 배포기와 인터럽트 전달이 필요하다. 이번 관측은 에뮬레이션한 단일 Cortex-A72에서 이뤄졌다. 실물 타이밍 및 기능안전 적격성은 별도 검증이 필요하다.
