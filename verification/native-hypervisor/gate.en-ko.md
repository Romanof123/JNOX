# Direct and hosted boot verification / 직접·호스트 부팅 검증

Run the gate on a Linux host with the JNOX native AArch64 build toolchain, `llvm-nm`, Python 3 and `qemu-system-aarch64`. From a clean checkout, select a new output directory. One build or QEMU process runs at a time. The output retains the ELFs, native manifest, per-boot serial and QEMU diagnostics, and a machine-readable result.

JNOX 네이티브 AArch64 빌드 도구, `llvm-nm`, Python 3, `qemu-system-aarch64`가 준비된 Linux 환경에서 실행한다. 깨끗한 체크아웃에서 새 출력 경로를 지정한다. 빌드와 QEMU 실행은 하나씩 진행된다. 결과에는 ELF 파일, 네이티브 매니페스트, 부팅별 직렬 출력과 QEMU 진단 및 JSON 측정 기록이 포함된다.

```sh
python3 verification/native-hypervisor/verify.py /tmp/jnox-hv-first-guest
```

| Run / 시험 | Observation / 관측 |
| --- | --- |
| Direct / 직접 부팅 | The ordinary guest kernel boots on one Cortex-A72 vCPU with virtualization disabled. After app exit, QMP stops CPU0 in EL1. The verifier walks the guest stage-1 tables to read the Rust sensor's writable symbols. / 가상화 기능을 끈 단일 Cortex-A72 vCPU에서 일반 게스트 커널을 부팅한다. 앱 종료 후 QMP로 EL1의 CPU0을 정지하고 게스트 1단계 변환표를 따라 Rust 센서의 실제 변수 값을 읽는다. |
| Hosted / 호스트 부팅 | The EL2 binary receives the same guest ELF via `fw_cfg`. Each of two guest entries must reproduce the entire direct guest UART sequence with a host-added prefix. An EL2 timer interrupt samples the EL1 terminal loop in both epochs. The verifier compares both interrupted PCs to that loop in the direct boot and samples the final app through both translation stages. / EL2 바이너리가 `fw_cfg`로 같은 게스트 ELF를 받는다. 두 게스트 실행 모두 직접 부팅과 동일한 직렬 출력에 호스트 접두사가 붙어야 한다. EL2 타이머 인터럽트가 각 실행에서 EL1 종료 루프를 관측한다. 두 복귀 주소를 직접 부팅의 루프와 대조하고 마지막 앱 변수도 2단계와 1단계 변환표를 함께 사용해 읽는다. |
| Isolation map / 격리 매핑 | EL2 reads back `HCR_EL2`, `VTCR_EL2` and `VTTBR_EL2`. The verifier matches the configured root to the host ELF and enumerates every valid descriptor in the stopped VM. It requires exactly 64 MiB of relocated guest RAM and two private GIC shadow pages. / EL2에서 읽은 제어 레지스터와 호스트 ELF의 루트 주소를 비교한다. 정지된 VM에서 유효한 모든 2단계 매핑을 열거해 재배치된 게스트 RAM 64 MiB와 전용 GIC 섀도 페이지 두 개만 매핑됐는지 확인한다. |
| Image refusal / 이미지 거부 | Three fresh emulator boots cover an absent image, an undersized file and a full-size ELF with an x86-64 machine identifier. All must park in EL2 after rejecting the input and before any guest entry. / 독립된 에뮬레이터 부팅 세 번에서 이미지 없음, 너무 짧은 파일, 길이는 정상이나 x86-64로 지정된 ELF를 각각 확인한다. 세 경우 모두 게스트 진입 전에 입력을 거부하고 EL2에서 대기해야 한다. |

The witness values are five arguments, sixteen samples, four yield completions, sum `3960` and exit `43`. The first hosted run supplies its own UART exit record. The final hosted run also supplies a physical memory sample. EL2 restarts one guest in place. Concurrent control tasks, interrupt delivery, physical deadlines, Linux and AAOS guests require separate trials.

기댓값은 인자 5개, 샘플 16개, 완료된 실행권 양보 4회, 합계 `3960`, 종료값 `43`이다. 첫 호스트 실행에서는 고유한 직렬 종료 기록을 확인한다. 두 번째 실행에서는 실제 메모리도 검사한다. EL2가 같은 게스트 하나를 다시 시작하는 시험이다. 동시 제어 태스크, 인터럽트 전달, 실물에서의 마감시간, Linux·AAOS 게스트는 별도 검증 항목이다.

See the [guest package](guest.en-ko.md) and [acceptance contract](../../docs/native-hypervisor-first-guest.en-ko.md).
