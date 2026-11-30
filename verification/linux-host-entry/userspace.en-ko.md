# Linux PID 1 on the JNOX hypervisor / JNOX 하이퍼바이저에서 Linux PID 1 실행

**Two separately started JNOX hosts booted the unmodified Alpine AArch64 Linux 6.18.65-0-virt guest to BusyBox PID 1.** Each guest used its normal `ttyAMA0` console to return the SHA-256 of a fresh challenge and requested shutdown. JNOX retained control of the emulated CPU at EL2 after both guests powered off. The direct Linux control used identical Image and initramfs bytes and also reached PID 1. [Measured source](https://github.com/Romanof123/JNOX/commit/dbe7d44b65004b467c01e75e5183134bbfe5f19e) · [Hashes and observations](evidence/userspace/receipt.json) · [Linux guest issue](https://github.com/Romanof123/JNOX/issues/501)

**독립적으로 시작한 JNOX 호스트 두 개에서 수정하지 않은 Alpine AArch64 Linux 6.18.65-0-virt가 BusyBox PID 1까지 부팅됐다.** 각 게스트가 일반 `ttyAMA0` 콘솔로 새로운 챌린지의 SHA-256을 보고한 뒤 전원 종료를 요청했다. 두 경우 모두 게스트 종료 후 JNOX 호스트가 에뮬레이터 CPU의 EL2에서 제어권을 유지했다. 동일한 Image와 initramfs를 사용한 Linux 직접 부팅도 PID 1에 도달했다.

The [independent replay](evidence/userspace-independent/README.md) traces the PID 1 syscall, its user buffers, timer interrupt completion and the PSCI return to EL2. A separate sleep run uses the same Image and initramfs to observe timer progress while Linux is idle. [독립 시험](evidence/userspace-independent/README.md)에서는 PID 1의 시스템 호출과 출력 버퍼, 타이머 인터럽트 완료, 종료 후 EL2 복귀를 확인했다. 같은 이미지의 별도 부팅에서 게스트가 1초간 잠들었다가 다시 실행되는 경로도 확인했다.

| Measured / 측정 항목 | Hosted boot 1 / 게스트 1 | Hosted boot 2 / 게스트 2 |
| --- | --- | --- |
| First QEMU EL1→EL0 return PC / 첫 EL0 복귀 주소 | `0xffffb17e44e4` | `0xffff845c44e4` |
| Physical timer IRQ 27 acknowledgements / 물리 타이머 IRQ 승인 | 832 | 839 |
| Host virtual timer injections / 호스트 가상 타이머 전달 | 832 | 839 |
| Guest GICV IAR reads returning 27 / 게스트 IRQ 27 승인 읽기 | 832 | 839 |
| Guest GICV EOIR writes of 27 / 게스트 IRQ 27 완료 쓰기 | 832 | 839 |
| Host maintenance IRQ 25 acknowledgements / 호스트 유지관리 IRQ 승인 | 832 | 839 |
| PSCI and final host / 종료 및 최종 호스트 | `SYSTEM_OFF`, EL2h | `SYSTEM_OFF`, EL2h |

The pinned BusyBox position-independent ELF has entry offset `0x44e4`. Its page offset matched each first guest EL0 PC. Both PID 1 responses matched their own challenges and offline replay rejected the other run's challenge. Each guest proceeded through the standard Linux shutdown path and invoked PSCI function `0x84000008` from EL1h. QMP observed the still-live host in its EL2 halt loop. These boots used separate emulator instances.

고정된 BusyBox PIE ELF의 진입 오프셋은 `0x44e4`이다. 두 실행에서 QEMU로 관측한 첫 게스트 EL0 PC의 페이지 오프셋이 일치했다. PID 1의 응답은 각각 자기 챌린지와 일치했고 두 챌린지를 바꿔 검증하면 거부됐다. 두 Linux 게스트 모두 표준 종료 경로에서 EL1h의 PSCI 함수 `0x84000008`을 호출했다. 이어서 QMP로 JNOX의 EL2 대기 루프를 관측했다. 두 실행은 서로 다른 에뮬레이터 인스턴스를 사용했다.

At the first Linux instruction, the gate checked the entire Image, initramfs and run-specific DTB in guest physical backing. It walked all live stage-2 leaves. These comprised 128 relocated 2 MiB RAM blocks and two execute-never Device pages for the GIC virtual CPU interface. Host distributor, physical CPU interface, hypervisor control, firmware and physical UART had no guest passthrough mappings. The original early-console trial stopped on GIC distributor identification. The functional guest now proceeds through the interrupt controller, timer and late serial console. The same source's default host passed the [native JNOX direct and repeated guest gate](../native-hypervisor/gate.en-ko.md).

Linux 첫 명령에서 실제 게스트 메모리의 Image, initramfs 및 실행별 DTB 전체를 검사했다. 활성 2단계 메모리 매핑을 열거한 결과 재배치된 2 MiB RAM 블록 128개와 GIC 가상 CPU 인터페이스용 실행 금지 장치 페이지 두 개가 있었다. 호스트 물리 GIC·하이퍼바이저 제어부·펌웨어·UART에 대한 직접 게스트 매핑은 없었다. 초기 콘솔 시험의 GIC 배포기 식별 지점을 지나 인터럽트, 타이머, 일반 콘솔을 사용했다. 같은 소스의 기본 JNOX 게스트 회귀 시험도 통과했다.

## Reproduce / 재현

Prepare the [pinned guest fixture and package](README.md#reproduce--재현). Use the functional source linked above for the measured build. The gate serializes a direct Linux control and two hosted Linux boots. The final command replays the QEMU GIC model events on the existing captures. It uses the decoder included with this report.

링크된 시험 절차에 따라 고정 게스트 패키지를 준비한다. 측정한 빌드에는 위에 링크된 소스를 사용한다. 직접 부팅 한 번과 호스트 부팅 두 번을 직렬로 실행한다. 마지막 명령은 이 기록과 함께 제공되는 디코더로 기존 가상 GIC 추적 기록을 오프라인 검증한다.

```sh
python3 verification/linux-host-entry/verify.py --userspace \
  --fixture "$fixture" --package "$work/package" --out "$work/linux-pid1"
python3 verification/native-hypervisor/verify.py "$work/native-regression"
python3 verification/linux-host-entry/userspace.py \
  --fixture "$fixture" --package "$work/package" --run "$work/linux-pid1"
```

The measured gate captured QEMU's actual GIC events. Its initial optional exception-name counter looked for a label absent from QEMU 6.2 and reported zero. Offline replay subsequently counted physical and virtual acknowledgements, IAR reads and EOIR writes directly from the captured QEMU GIC model events. The counts in the table also match the independently recorded host timer counters. They describe two particular boots. Physical latency, concurrent safety workloads, SMP, AAOS, DMA assignment and product qualification each require additional evidence.

측정 게이트는 QEMU의 GIC 이벤트를 수집했다. 초기 보조 카운터는 QEMU 6.2에 없는 예외 이름을 찾아 0을 기록했다. 이후 실제 GIC 모델이 남긴 물리·가상 승인, IAR 읽기 및 EOIR 쓰기를 오프라인에서 직접 집계했으며 표의 횟수는 호스트가 별도로 기록한 타이머 횟수와도 일치한다. 횟수는 이 두 번의 부팅에서 관측한 값이다. 실물 지연시간, 안전 태스크와 동시 실행, SMP, AAOS, DMA 할당 및 제품 적격성은 별도의 검증 대상이다.
