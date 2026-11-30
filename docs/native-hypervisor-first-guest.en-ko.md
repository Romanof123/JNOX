# First hosted JNOX guest / 첫 JNOX 게스트

CAP-017 · REQ-001/004/008/011 · [First boot #499](https://github.com/Romanof123/JNOX/issues/499) · [Product guest selection #497](https://github.com/Romanof123/JNOX/issues/497)

## Reference profile / 기준 구성

The optional JNOX EL2 monitor owns one AArch64 CPU and launches one separately packaged JNOX guest at EL1 on QEMU virt. The guest's ordinary Rust EL0 sensor program processes bytes 240 through 255, yields via the native syscall interface, and returns an application result. Compare the same guest kernel and application bytes in a direct boot and a hosted boot. Running the emulator alone does not demonstrate that JNOX is the host.

Use the virtual firmware file `opt/org.jnox/guest-elf` to supply the guest ELF. Keep monitor code, translation tables, firmware input and guest execution RAM separate. Map only guest-owned RAM with EL2 stage-2 translation. Handle the guest's PL011 console accesses in the monitor. The reference guest receives no DMA device. The monitor owns the physical console, labels guest messages, and records entry, reentry and epoch transitions. Check the source and architectural execution at both privilege boundaries.

The hosted profile may interpret the terminal wait of this specific guest as a request to end an epoch. Restore the guest's initial execution state and contents before a second launch. A rebooted guest reaching its application again establishes a restart in this configuration. A separate control heartbeat running throughout a guest stall, bounded latency, other guest operating systems, a product trust chain and real-board qualification have their own acceptance criteria.

QEMU virt의 가상 CPU 한 개에서 JNOX가 EL2 호스트를 소유하고, 별도 JNOX 커널을 EL1에서 부팅한다. 게스트가 일반 Rust 앱을 EL0에서 실행해 실제 시스템 호출과 종료 결과를 내는지 확인한다. 직접 부팅과 호스트 경유 부팅에 동일한 게스트 바이너리를 사용한다. 호스트 전용 메모리·펌웨어·장치는 게스트 RAM 범위와 분리한다. Linux 사용자 공간, AAOS 프레임워크, 게스트 장애 중 독립 제어 태스크의 마감시간, 실물 DMA는 별도 검증 대상이다.

## Acceptance observations / 관측 기준

- Pin host ELF, guest kernel ELF and application ELF hashes and record the emulator, target and build commands. Keep input identity separate from arithmetic and syscall evidence.
- Correlate EL2 entry and stage-2 configuration with genuine EL1 boot and the EL0 application's return. Identify who produced each console stream and how the VM returned to the monitor.
- For each claimed restart, record separate entry and exit events, the restored guest state and the new app run. A fresh verifier should examine the guest and host independently of their printed claims.

호스트·게스트·앱의 해시, 빌드 명령, QEMU 설정을 고정한다. EL2 진입, 2단계 주소 변환, EL1 게스트 및 EL0 앱의 실행을 서로 대조한다. 게스트를 다시 시작했다면 두 실행의 진입·종료와 상태 초기화 근거를 남긴다.
