# J-NOX

[English](README.md) · 한국어

[개발 가이드](docs/developer-guide.ko.md) · [QEMU에서 Rust 보안 모니터와 TEE 부팅하기](verification/tee-smc/README.md) · [파일시스템 계획](docs/filesystem-plan.md) · [근거 문서 목록(llms.txt)](https://raw.githubusercontent.com/Romanof123/JNOX/main/llms.txt)

J-NOX(JNOX, 제이녹스)는 기능안전 요구사항이 있는 임베디드 시스템을 위해 Rust로 개발하는 실시간 운영체제(RTOS)입니다. 예측 가능한 실행 시간과 격리, 멀티스레딩, 응용 프로그램과 장치 드라이버 지원을 우선합니다.

J-NOX는 **Just-enough Nucleus, Open eXtensions**의 약자입니다. 신뢰 커널을 작게 유지하며, 장치 드라이버는 J-NOX용 Rust로 작성하거나 선별한 Linux C 원본을 J-NOX용으로 빌드합니다.

## Arm64(AArch64) QEMU 실행 결과

- **ZCU102 태스크 감시.** Rust 커널이 보드의 Cadence UART와 타이머 인터럽트로 C·Rust 앱을 실행했습니다. 한 태스크가 두 번째 완료 신호를 누락하자 85 ms 감시기가 해당 태스크를 중단했고, 같은 앱의 다른 태스크와 Rust 앱은 계속 실행됐습니다. [보드 소스와 시험 원본](verification/zcu102/evidence/README.md)

- **`main`의 네이티브 C 셸.** QEMU `virt` 단일 코어에서 FIFO 스케줄링으로 `cat sample.txt | wc -l`을 실행했습니다. 줄바꿈 문자가 두 개인 입력을 별도 실행 파일인 `cat`과 `wc`가 처리했고, `wc`는 숫자 `2`와 줄바꿈을 출력했습니다. 셸과 두 프로그램의 종료 상태는 모두 0이었습니다. [셸 독립 검증](https://github.com/Romanof123/JNOX/blob/c6c78d5619b0533fde44123ded132eea1e55bbca/docs/evidence/native-pipe-ipc-release.en-ko.md)
- **`main`에서 실행한 Linux C 드라이버.** J-NOX 네이티브 서비스가 Linux `virtio_net.c`의 원본 송신 완료 콜백을 실행했습니다. 독립 검증에서는 QEMU 부팅 두 번에 걸쳐 부팅당 콜백 진입 80회와 게스트 응답 80건을 대조했습니다. [드라이버 검증](https://github.com/Romanof123/JNOX/blob/5dabcd904a83b0301650c971d4eba4e884fd1eb5/docs/evidence/native-linux-net-tx-irq/README.md)
- **초안 PR #505의 Alpine Linux 게스트.** 별도 실험에서는 QEMU로 에뮬레이션한 Cortex-A72 코어 하나에서 J-NOX가 EL2 호스트로 동작했고, Alpine Linux 게스트가 BusyBox PID 1까지 부팅됐습니다. 독립 검증에서 두 번 부팅해 매번 새로 준 입력에 대한 응답을 확인했습니다. [초안 PR #505](https://github.com/Romanof123/JNOX/pull/505) · [게스트 독립 검증](https://github.com/Romanof123/JNOX/blob/8242428779fe9c9cebaea41c239b13e6cba2ab94/verification/linux-host-entry/evidence/userspace-independent/README.md)

자동차 적용에서는 특정 제품 구성의 ISO 26262 ASIL D 안전 목표를 지향합니다. 제품 인증과 실보드 검증은 남아 있습니다. [제품 기획](https://github.com/Romanof123/JNOX/blob/c6c78d5619b0533fde44123ded132eea1e55bbca/docs/product-plan.md)

## 시스템 아키텍처

![사용자 앱, Rust 마이크로커널, 격리된 드라이버, 보드 지원, 하드웨어 순서로 쌓은 J-NOX 계층도](docs/diagrams/system-architecture.ko.svg)

점선은 계획 중인 구성을 나타냅니다. AArch64 QEMU에서 선별한 Linux 드라이버의 원본 콜백은 J-NOX 네이티브 서비스로 실행됩니다. 소스가 사용하는 Linux API는 어댑터가 제공하며 커널은 J-NOX 하나만 부팅합니다. [드라이버 검증 기록](https://github.com/Romanof123/JNOX/tree/5dabcd904a83b0301650c971d4eba4e884fd1eb5/docs/evidence/native-linux-net-tx-irq) · [아키텍처와 격리 설계](docs/architecture.md)

## 화면, X11 및 커널 로그

AArch64 QEMU virt에서 선택형 Rust 화면 서비스가 입력을 받아 게스트 화면을 갱신한다. 네이티브 C X11 앱은 외부 X 서버가 그린 창을 같은 게스트 화면에 표시할 수 있다. 대화형 시리얼 셸에서는 `dmesg`로 최근 커널 이벤트를 읽는다. 로컬 Rust 앱 두 개가 각자 만든 창을 겹쳐 표시하고 포커스된 앱으로 입력을 전달하는 구성도 검증했다. [로컬 창과 게스트 캡처](docs/evidence/native-window-pair.en-ko.md) · [실제 화면과 검증 원본](docs/evidence/native-display-x11-shell.en-ko.md) · [X11 예제 빌드](examples/native-x11/README.md) · [상주 합성기와 Xwayland](https://github.com/Romanof123/JNOX/issues/412)

## 네이티브 앱과 IPC

AArch64 QEMU `virt`에서는 텍스트 정책 파일로 네이티브 C·Rust 태스크의 주기, 우선순위, 마감과 선택적 감시 시간을 지정합니다. 예제에서는 앱 5개를 패키징하고 같은 ELF를 재사용해 감시 설정을 변경합니다. [태스크 정책 예제 빌드 및 부팅](examples/native-task-policy/README.md)

단일 코어 AArch64 QEMU `virt`에서 네이티브 C 셸로 `cat sample.txt | wc -l`을 실행할 수 있습니다. 셸은 두 실행 파일을 별도 프로세스로 기동하고 파이프로 연결한 뒤 두 종료 상태를 회수합니다. SDK 예제에 빌드 명령과 입력 파일이 있습니다. [셸 예제 실행](examples/native-shell-pipeline/README.md) · [출력과 종료 상태 독립 검증](docs/evidence/native-pipe-ipc-release.en-ko.md)

FIFO·RR 가상 환경에서 각자 지정한 조건으로 검증을 마친 IPC는 아홉 계열입니다. 동기 호출, 유한 메일박스, 펄스·이벤트, 대기 집합, 공유 버퍼 대여, 로컬·IPv4 소켓, 파이프·이름 있는 FIFO, 발행·구독, 메일박스 전송 권한 전달을 지원합니다. 열 번째인 안전 허가 채널은 시간 조건을 검증 중입니다. [IPC 요구사항과 판정](https://github.com/Romanof123/JNOX/issues/24) · [안전 채널 시간 검증](https://github.com/Romanof123/JNOX/issues/389)

AArch64 QEMU `virt`에서 네이티브 앱은 사용자 모드(EL0)에서 단조 시계의 경과 시간을 읽을 수 있습니다. C에서는 `clock_gettime(CLOCK_MONOTONIC, &ts)`를 호출하고 Rust에서는 안전한 `jnox_native::monotonic_time()`으로 성공 시 `Duration`을 받습니다. [응용 프로그램 시계 검증](docs/evidence/evd-112.md) 단조 시계의 절대 기한까지 기다리려면 C에서 `clock_nanosleep`, Rust에서 `jnox_native::sleep_until`을 호출합니다. [대기 예제와 실행 명령](docs/native-c-abi.md#단조-시계의-절대-기한까지-대기)

네이티브 배치 앱에 공개 시각과 서비스 추정치를 주고 SJF·SRTF·HRRN으로 실행할 수 있습니다. [앱 빌드와 배치 설정](examples/native-batch/README.md)

앱별 가중치로 추첨 또는 스트라이드 스케줄링을 선택할 수 있습니다. [시드·배정 창 설정과 앱 실행](docs/native-c-abi.md#네이티브-앱-추첨과-스트라이드-배정)

한 프로세스의 네 스레드에 우선순위를 지정하고 우선순위 상속·즉시 천장·기한부 뮤텍스 대기를 선택할 수 있습니다. [C·Rust 속성과 패키징](docs/native-c-abi.md#네-스레드의-우선순위와-뮤텍스-설정)

선택형 공학 구성에서 네이티브 프로세스에 개별 CPU 예산과 공유 상위 예산을 지정할 수 있습니다. [계층형 앱과 단일 CRC 설정](docs/native-c-abi.md#프로세스별-계층형-cpu-예산-설정) 부팅 전체의 유휴 재충전 지연과 최초 위반은 일반 UART에서 읽을 수 있습니다. [상태 판독기](docs/native-c-abi.md#유휴-재충전-상태-확인)

EEVDF 텔레메트리 배포는 커널에 링크한 Rust EL1 작업 세 개를 각자의 16 KiB 스택에서 실행합니다. 저장소 루트에서 다음 명령으로 QEMU를 한 번 부팅하고 원본을 새 디렉터리에 보존합니다. 보관한 세션 해시로 게스트를 다시 띄우지 않고 결과를 재구성할 수 있습니다.

~~~sh
python3 tools/eevdf_telemetry.py run --out first-run
python3 tools/eevdf_telemetry.py replay --run first-run --session-sha256 "$(cat first-run/session.sha256)"
~~~

[도구 설정, 원본 파일과 판정 기준](docs/eevdf-telemetry-deployment.en-ko.md)

텔레메트리 앱에 경보 게시 기한을 지정하고 각 회차의 지연·여유 시간과 백그라운드 CRC 결과를 읽을 수 있습니다. [배포 및 JSON 판독](examples/native-multilevel/README.md#m4-telemetry-deployment--m4-경보-게시-배포)

실행 가능한 앱이 하나여도 가중 퀀텀을 유지하고 지정 횟수의 퀀텀 종료나 기상을 앱에 알릴 수 있습니다. [가중 모니터 패키징과 실행](examples/native-weighted/README.md#original-weighted-monitor--원래-가중치-모니터)

C 서비스에 슬롯 예산을 배정하고 남은 시간에 Rust 백그라운드 앱을 실행할 수 있습니다. [폴링·지연·산발 서버 빌드 및 실행](examples/native-aperiodic/README.md)

두 앱과 커널 유휴에 밀리초 단위 CPU 창을 배정할 수 있습니다. [반복 시간표 예제](examples/native-cyclic/README.md)

Pi 4 모델에서 네이티브 C·Rust 프로세스를 FIFO 또는 RR로 실행할 수 있습니다. [앱 빌드와 부팅](docs/native-c-abi.md#pi-4-모델에서-두-네이티브-앱-실행)

작업 스레드에 공유 표본 버퍼를 넘기고 조인으로 결과를 회수할 수 있습니다. 저장소 루트에서 협력형 C 예제를 빌드합니다.

~~~sh
python3 tools/build_native_el0.py --out output/native-threads/c --threads 2 --source examples/native-threads/sensor.c
~~~

[네이티브 작업 스레드 생성 및 조인](examples/native-threads/README.md)

메인과 작업 스레드가 CPU0에서 시간을 나눠 쓰도록 하려면 두 스레드 패키지에 `--policy rr --quantum-ticks 625000`을 추가합니다. [라운드로빈 스트림 예제](examples/native-thread-rr/README.md)

두 스레드 네이티브 패키지에서 C 메인과 Rust 작업자는 같은 뮤텍스로 공유 집계를 보호할 수 있습니다. 예제는 잠금 하나로 표본 수·합·제곱합을 갱신합니다. [C·Rust 센서 예제 빌드 및 부팅](examples/native-thread-mutex/README.md)

같은 센서 실행 파일을 두 슬롯에 배치하고 각각 다른 인수를 전달할 수 있습니다. Linux 또는 WSL의 저장소 루트에서 아래 명령을 실행하면 주 앱은 [16,32)의 합을, 동료는 [64,96)의 최솟값과 최댓값을 계산합니다.

~~~sh
sh sdk/native-aarch64/build.sh examples/native-argv/sensor.c sensor.elf
python3 tools/build_native_el0.py --out sensor-pair --elf sensor.elf \
    --arg sum --arg 16 --arg 32 --arg 'west rack' \
    --peer-elf sensor.elf --peer-arg minmax --peer-arg 64 --peer-arg 96 --peer-arg ''
~~~

[패키지 부팅과 Rust UTF-8 예제](examples/native-argv/README.md)

C·Rust 앱을 주기 또는 상대 마감 순위로 스케줄링해 반복 실행할 수 있습니다. 각 앱은 주기 사이에도 자기 상태를 유지합니다. [네이티브 주기 작업 패키징](docs/native-c-abi.md#네이티브-주기-작업의-rmdm-실행)

세 번째 네이티브 ELF에 100 ms 슬롯을 예약하고 남은 슬롯에서 EDF 또는 LLF로 두 계산 작업을 실행할 수 있습니다. [체크섬·히스토그램·반복 센서 서비스 빌드와 실행](examples/native-deadline-service/README.md)

네이티브 작업 최대 세 개에 시작 가능 시각·마감·예상 CPU 비용을 지정할 수 있습니다. 격자 경계에서 긴급 작업이 실행 가능해지면 EDF가 배치 계산을 선점할 수 있습니다. [네이티브 EDF 패키지 실행](docs/native-c-abi.md#네이티브-앱의-격자-기반-edf)

Linux 또는 WSL의 저장소 루트에서 새 출력 디렉터리에 가중 분석 패키지를 빌드한 후 C CRC·Rust 히스토그램 쌍을 단일 QEMU CPU에서 실행한다.

~~~sh
python3 tools/weighted_analytics.py build --out output/weighted-analytics
python3 tools/weighted_analytics.py boot --out output/weighted-analytics --variant pair
~~~

[가중 분석 패키지 운영 안내](docs/weighted-analytics-deployment.en-ko.md)

네이티브 ELF마다 가중치를 지정해 C 체크섬 계산과 Rust 히스토그램 계산처럼 준비된 앱 간에 CPU 서비스를 배분할 수 있습니다. [가중 패키지 실행](docs/native-c-abi.md#네이티브-앱의-가중-cpu-서비스)

독립 빌드한 C·Rust 앱을 최대 세 개까지 패키징하고 각 앱에 고정 우선순위를 줄 수 있습니다. FIFO는 동순위 순서를 유지하고 RR은 명시적인 양보 없이 동순위 계산을 교대로 실행합니다. [고정 우선순위 앱 실행](docs/native-c-abi.md)

네이티브 C 프로세스와 별도로 빌드한 Rust 프로세스를 한 이미지에 담아 각자의 데이터를 유지하면서 CPU0을 서로 양보할 수 있습니다. [네이티브 프로세스 두 개 패키징 및 실행](docs/native-c-abi.md#협력형-네이티브-프로세스-두-개-실행)

AArch64 QEMU `virt`에서 네이티브 v1 SDK로 빌드한 정적 C 실행 파일 하나가 사용자 모드(EL0)에 진입해 37을 계산하고 종료값 37을 전달했습니다. 표준 출력 쓰기 시스템 호출은 `-ENOSYS`를 반환했고 출력은 0바이트였습니다. [네이티브 C 시작·종료 검증](docs/native-el0-startup.md)

AArch64 QEMU에서 커널에 링크한 Rust 작업을 고정 우선순위 FIFO와 라운드로빈으로 실행할 수 있습니다. 두 정책 모두 Raspberry Pi 4 모델에서도 부팅했습니다. 별도의 Pi 4 모델 실행 6회에서는 중단된 CRC 작업이 전역 스케줄링에서 다른 코어로, 분할·클러스터 스케줄링에서 같은 코어로 복귀해 계산을 마쳤습니다. [CRC 작업 복귀 기록](https://github.com/Romanof123/JNOX/blob/447e777d7a007fef405d5f9a6ac3c38ead475a15/docs/evidence/pi4-crc-mainline-first.en-ko.md) 스케줄링 출시 표에는 시험한 구성별 근거와 남은 작업이 연결되어 있습니다. [Rust 작업 실행](docs/fixed-runtime.md) · [Pi 4 모델 검증](docs/evidence/evd-031.md) · [스케줄링 출시 표](docs/scheduling-release-cases.md)

단일 코어 QEMU에서 세 배치 정책으로 표본 요약, 임계값 이상 표본 집계, 잘못된 입력 거절을 확인했습니다. 별도의 중첩 그룹 작업은 할당량 창 세 개에 걸쳐 재개되어 누적 합계 100224를 확인했습니다. [배치 결과](docs/evidence/admitted-telemetry-batch-first.en-ko.md) · [중첩 그룹 결과](docs/evidence/recurring-hierarchical-first.en-ko.md)

단일 코어 QEMU `virt` 모델에서는 마감이 가장 이른 작업을 선택하는 EDF, 일정 주기로 남은 여유 시간이 가장 짧은 작업을 선택하는 LLF, 가중치로 CPU 시간을 배분하는 가상 실행시간 스케줄러도 실행할 수 있습니다. EDF·LLF 시험은 선점된 Rust 작업이 저장된 명령 위치로 복귀하는지 확인합니다. 가중치 시험은 두 작업의 CPU 점유율과 잠든 동료를 깨운 뒤 실제로 실행되기까지 걸린 시간을 측정합니다. [EDF·LLF 실행](docs/ordinary-deadline-plan.md) · [가중치 작업 실행](docs/ordinary-weighted.md)

첫 기준선은 **기획 초안 0.1**입니다. 자동차 적용에서는 특정 제품 구성의 ISO 26262 ASIL D 안전 목표를 지원하고 ISO/SAE 21434에 따라 사이버보안을 개발하는 것을 목표로 합니다. 적용 제품 선정, 실보드 검증, 안전 상태 승인과 인증은 남아 있습니다. 가상 벤치에는 별도의 안전 매개변수를 정했습니다. [벤치 안전 결정](docs/safety-parameters.md)

| 시작 문서 | 다루는 내용 |
| --- | --- |
| [제품 기획](docs/product-plan.md) | 제품 목표, 지원 플랫폼, 범위, 단계별 산출물 |
| [플랫폼 기능 기준선](docs/platform-capabilities.md) | 기본 기능, 선택 서비스, 추가 기능 제안과 기능별 합격 조건 |
| [안전·보안 개념](docs/safety-security-concept.md) | 위험·위협 후보, 가정, 안전 경계와 초기 분석 계획 |
| [기능안전팀의 첫 벤치 결정](docs/safety-parameters.md) | 가상 출력의 안전 상태와 시간 예산, 제품 값 확정에 필요한 근거 |
| [시스템 요구사항](docs/requirements.md) | 추적 ID가 붙은 요구사항과 합격 기준 |
| [시스템 아키텍처](docs/architecture.md) | 커널, 드라이버 격리, 스케줄링, 포팅, 서비스 설계 |
| [커널 아키텍처 선택](arch/README.ko.md) | AArch64 백엔드와 빌드 인터페이스 |
| [애플리케이션 추적 계약](docs/application-tracing.md) | 사건과 요청 타임라인, 수집 한계 및 단계별 검증 제안 |
| [M1 Rust 커널 첫 부팅](docs/m1-boot.md) | AArch64 QEMU에서 부팅할 최소 커널의 범위와 UART 합격 조건 |
| [Pi 4 실보드 준비](docs/boards/pi4-p1.md) | SD 부팅 파일, 직렬 연결, 에뮬레이터와 실보드의 개별 인수 기준 |
| [M1 타이머 선점](docs/m1-scheduler.md) | 한 번의 부팅에서 타이머 인터럽트, 높은 우선순위 스레드 실행, 중단된 스레드 복귀를 확인하는 기준 |
| [M1 동일 우선순위 FIFO](docs/m1-fifo.md) | 같은 우선순위 스레드의 준비 순서, CPU 양보와 복귀를 확인하는 기준 |
| [Rust 작업 테이블로 커널 실행](docs/fixed-runtime.md) | AArch64 고정 우선순위 커널을 빌드하고 앱 작업 테이블을 선택해 FIFO·라운드로빈 실행 |
| [일반 Rust 배치 작업](docs/ordinary-batch.md) | 실행 중 작업 제출, 지연 도착, SJF·SRTF·HRRN 선택과 실제 프레임 검증 |
| [다단계 큐 실행](docs/ordinary-multilevel.md) | MLQ와 MLFQ에서 Rust 작업을 실행하고 대기, 우선순위 강등·상향이 실제 실행 순서에 미치는 영향 확인 |
| [스케줄링 정책과 라운드로빈](docs/scheduling-policies.md) | 고전·현대 정책의 선택·예산·격리 조건과 정책별 실행 검증 |
| [IPC 프로파일](docs/ipc-mechanisms.md) | 단일 코어 AArch64 QEMU의 FIFO·RR에서 IPC 10개 기능군 중 9개가 해당 시험을 통과했다. 종단 간 안전 허가 채널은 1 ms 단계 시간 요건의 검증이 남아 있다. [기능군별 판정](https://github.com/Romanof123/JNOX/issues/24) · [시간 측정과 미결 사항](https://github.com/Romanof123/JNOX/issues/389) |
| [검증 계획](docs/verification-plan.md) | 시험 방법, 합격 판정, 실기기 검증, 증거 형식 |
| [개발 수명주기와 변경관리](docs/lifecycle.md) | 기획에서 구현·검증까지의 문서 연결, 변경 시 재설계 및 재승인 절차 |
| [현재 작업과 팀 인계](https://github.com/Romanof123/JNOX/issues/6) | 진행 중인 티켓, 다음 담당 팀, 독립 검증 및 병합 보류 상태 |
| [추적 링크](trace/links.csv) | 문서 간 관계를 자동 검사할 수 있는 데이터 |

작업 양식은 [변경 요청](.github/ISSUE_TEMPLATE/change-request.md), [PR 인계](.github/pull_request_template.md), [검증 증거](docs/templates/verification-evidence.md)에서 확인할 수 있습니다.

## 라이선스

별도 조건이 명시된 파일을 제외하고, J-NOX가 직접 작성한 코드·예제·문서는 [MIT 라이선스](LICENSE-MIT)와 [Apache 라이선스 2.0](LICENSE-APACHE) 중 하나를 선택해 사용할 수 있습니다(`MIT OR Apache-2.0`). 재사용한 Linux 드라이버와 저장소에 포함된 외부 패키지 등 제3자 자료에는 원래 라이선스와 고지가 적용됩니다.
