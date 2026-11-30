# First hosted JNOX guest / 첫 JNOX 게스트

CAP-017 · REQ-001/004/008/011 · [First boot #499](https://github.com/Romanof123/JNOX/issues/499) · [Product guest selection #497](https://github.com/Romanof123/JNOX/issues/497)

## Reference profile / 기준 구성

The optional JNOX EL2 monitor owns one AArch64 CPU and launches one separately packaged JNOX guest at EL1 on QEMU virt. The guest's ordinary Rust EL0 sensor program processes bytes 240 through 255, yields via the native syscall interface, and returns an application result. Compare the same guest kernel and application bytes in a direct boot and a hosted boot. Running the emulator alone does not demonstrate that JNOX is the host.

Use the virtual firmware file `opt/org.jnox/guest-elf` to supply the guest ELF. Keep monitor code, translation tables, firmware input and guest execution RAM separate. Map the guest's RAM and its two private GIC shadow pages with EL2 stage-2 translation. Handle the guest's PL011 console accesses in the monitor. The reference guest receives no DMA device. The monitor owns the physical console, labels guest messages, and records entry, reentry and epoch transitions. Check the source and architectural execution at both privilege boundaries.

The host programs the EL2 physical timer (GICv2 interrupt 26) to regain control. When it interrupts EL1 in the guest's terminal wait loop, the monitor checks the instructions in the original ELF and at the physical address reached through both active translation stages. It then restores the guest RAM and boot state before the next launch. A single stepped-through restart establishes this behavior for the reference workload. A separate control heartbeat running throughout a guest stall, bounded latency, other guest operating systems, a product trust chain and real-board qualification have their own acceptance criteria.

QEMU virt의 가상 CPU 한 개에서 JNOX가 EL2 호스트를 소유하고, 별도 JNOX 커널을 EL1에서 부팅한다. 게스트가 일반 Rust 앱을 EL0에서 실행해 실제 시스템 호출과 종료 결과를 내는지 확인한다. 직접 부팅과 호스트 경유 부팅에 동일한 게스트 바이너리를 사용한다. 호스트 전용 메모리·펌웨어·장치는 게스트 RAM 범위와 분리한다. Linux 사용자 공간, AAOS 프레임워크, 게스트 장애 중 독립 제어 태스크의 마감시간, 실물 DMA는 별도 검증 대상이다.

호스트는 EL2 전용 타이머의 26번 인터럽트로 제어권을 되찾는다. 인터럽트 시점의 EL1 명령 주소가 종료 대기 루프인지 원본 ELF와 현재 두 단계 주소 변환을 거친 메모리에서 확인한다. 다음 부팅 전에 게스트 RAM과 진입 상태를 복원한다. 앱이 계산을 끝냈는지는 시험에서 종료 코드와 앱 메모리를 별도로 읽어 확인한다.

## Resource ownership / 자원 소유권

| Resource / 자원 | Assignment in this reference / 기준 구성의 할당 |
| --- | --- |
| CPU | One Cortex-A72 vCPU. The monitor enters at EL2, the separately loaded JNOX kernel runs at EL1 and its native app at EL0. / 가상 CPU 한 개에서 호스트, 게스트 커널, 앱이 각각 EL2, EL1, EL0을 사용한다. |
| RAM | The guest sees 64 MiB beginning at guest physical address `0x40000000`. Stage 2 maps it to host physical addresses starting at `0x48000000`. An epoch starts by clearing that RAM and restoring the ELF load segments. / 게스트 RAM의 실제 저장 영역과 호스트 주소 공간을 구분한다. 게스트를 다시 시작할 때 RAM을 비우고 원본 ELF에서 복원한다. |
| Serial and firmware / 직렬·펌웨어 | EL2 reads the guest ELF from QEMU firmware and owns the PL011 serial port. Guest console writes trap to EL2, which prefixes and forwards them. / 호스트가 게스트 파일을 읽으며, 게스트의 콘솔 출력은 EL2를 거친다. |
| Interrupts and time / 인터럽트·시간 | The guest initializes two private pages in place of GICv2 distributor and CPU-interface registers. This profile masks guest interrupts. EL2 initializes the guest timer controls for each entry. Concurrent control-task deadlines and guest interrupt delivery have separate acceptance tests in #497. / 게스트에 GIC 초기화용 전용 페이지 두 개를 제공한다. 이 구성은 게스트 인터럽트를 마스킹하고 매 진입 시 게스트 타이머 제어 상태를 초기화한다. |
| DMA | No DMA master is assigned to the guest. Real-board device assignment requires a separate ownership and IOMMU/SMMU test. / 이 게스트에는 DMA 장치를 할당하지 않는다. 실보드의 장치 소유권과 DMA 격리는 별도 시험 대상이다. |

## Acceptance observations / 관측 기준

- Pin host ELF, guest kernel ELF and application ELF hashes and record the emulator, target and build commands. Keep input identity separate from arithmetic and syscall evidence.
- Correlate EL2 entry and stage-2 configuration with genuine EL1 boot and the EL0 application's return. Identify who produced each console stream and how the VM returned to the monitor.
- For each claimed restart, record separate entry and exit events, the restored guest state and the new app run. A fresh verifier should examine the guest and host independently of their printed claims.

호스트·게스트·앱의 해시, 빌드 명령, QEMU 설정을 고정한다. EL2 진입, 2단계 주소 변환, EL1 게스트 및 EL0 앱의 실행을 서로 대조한다. 게스트를 다시 시작했다면 두 실행의 진입·종료와 상태 초기화 근거를 남긴다.

The [development record](../verification/native-hypervisor/evidence/development/results.en-ko.md) gives the direct boot, two hosted runs, all three rejected inputs and the first failed restart. Use the [repeat procedure](../verification/native-hypervisor/gate.en-ko.md) to run the same guest on both paths.

[개발 시험 기록](../verification/native-hypervisor/evidence/development/results.en-ko.md)에서 직접 부팅, 두 차례 호스팅 부팅, 세 가지 입력 거부와 첫 재시작 실패를 확인할 수 있다. [재현 절차](../verification/native-hypervisor/gate.en-ko.md)에 따라 같은 게스트를 두 방식으로 실행한다.

The [independent debugger run](../verification/native-hypervisor/independent.en-ko.md) observed the Rust app at EL0, its exit syscall into the EL1 guest, and the timer return to EL2 in both runs. A marker placed in unused guest RAM survived the first run and was zero before the second entry. Both runs produced a sum of 3960, four completed yields and exit 43.

[독립 디버거 시험](../verification/native-hypervisor/independent.en-ko.md)에서 두 번 모두 EL0 앱 실행, 종료 시스템 호출의 EL1 진입, 타이머에 의한 EL2 복귀를 관측했다. 첫 실행 중 유지된 게스트 RAM 표식은 두 번째 진입 전에 0으로 초기화됐다. 두 실행 모두 합계 3960, 실행권 양보 4회, 종료 코드 43을 확인했다.
