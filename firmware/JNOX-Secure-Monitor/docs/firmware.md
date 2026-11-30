# EL3 firmware contract · EL3 펌웨어 규약

The host runs one Cortex-A72 with QEMU `virt-6.2,secure=on,virtualization=off,gic-version=2`, 128 MiB of normal RAM, a raw monitor/TEE flash image and a separately loaded kernel ELF. Reset executes the first instruction of the monitor. The TEE and the host-provided images are trusted. QEMU secure SRAM prevents normal-world access. The S-EL1 payload and EL3 have a software ownership agreement within this SRAM and share the secure physical address space.

QEMU 시험은 Cortex-A72 한 개, 일반 RAM 128 MiB, 두 보안 이미지를 담은 플래시와 별도 커널 ELF를 사용한다. 모니터는 리셋 주소에서 시작한다. 호스트 이미지와 TEE는 신뢰 대상이다. 일반 영역은 보안 SRAM에 접근할 수 없다. 보안 물리 주소 공간은 S-EL1과 EL3가 공유하며 각 이미지의 SRAM 사용 범위는 소프트웨어 규약으로 정한다.

| Resource / 자원 | Address / 주소 | Contract / 규약 |
| --- | --- | --- |
| EL3 flash | `[0, 0x20000)` | Linked at zero, linker enforces capacity / 주소 0에 링크, 링커가 용량을 검증 |
| S-EL1 flash entry | `0x20000` | Fresh function entry for every accepted NS call / 허용한 비보안 호출마다 처음부터 진입 |
| Secure completion instruction | `0x20040` | Fixed `smc #0`, observed ELR must equal `0x20044` / 완료 명령·복귀 주소 고정 |
| EL3 SRAM | `[0x0e000000, 0x0e010000)` | Private descending stack, 16-byte alignment / 16바이트 정렬 하향 스택 |
| S-EL1 SRAM | `[0x0e010000, 0x0e020000)` | Independent stack set to upper bound on each entry / 진입마다 설정하는 별도 스택 |
| NS kernel | `0x40200000` | EL1h, DAIF masked, MMU and data cache off / EL1h, DAIF 마스크, MMU·데이터 캐시 비활성 |

## Calls and fault handling · 호출과 고장 처리

The monitor checks that both entry addresses contain a programmed instruction and the fixed TEE completion instruction encodes `smc #0`. Missing or misplaced images can hit `monitor_bad_handoff`. Image hashes and ELF segment placement are checked by the host. The instruction checks do not authenticate firmware.

모니터는 두 진입 위치가 빈 값·소거 값인지, 지정한 완료 위치에 `smc #0`이 있는지 검사한다. 실패하면 `monitor_bad_handoff`에서 EL3 정지 경로로 분기한다. 호스트에서 ELF 구간 배치와 해시를 확인한다. 부팅 시 명령 검사로 이미지의 출처까지 확인할 수는 없다.

Only an AArch64 EL1h synchronous `smc #0` may enter dispatch. The single-core EL3 stack identifies an idle call boundary or a single outstanding transaction. An NS `VERSION` enters the TEE with its original `x0…x7`. Every other NS FID returns `(-1,0,0,0)` immediately. A secure completion must come from the fixed completion PC and present `0xc3004a01` in `x0`. The Rust policy checks the returned `x1…x4` against the original request. Seven zero arguments permit `(0,1,0,0)`; any nonzero argument permits `(-2,0,0,0)`. The accepted tuple is returned to NS in `x0…x3`.

EL3는 AArch64 EL1h의 동기 `smc #0`만 처리한다. 단일 코어 EL3 스택 깊이로 유휴 상태와 진행 중인 호출 한 건을 구분한다. 비보안 VERSION의 원래 `x0…x7`을 TEE에 넘긴다. 다른 비보안 호출은 즉시 미지원을 반환한다. 보안 완료는 주소, 완료 ID와 진행 중인 요청이 모두 맞아야 한다. Rust 정책은 원래 인자 일곱 개에 따라 보안 반환값 전체를 검사한 뒤 공개 튜플만 비보안 `x0…x3`에 돌려준다.

Unexpected exception class, immediate, caller state, active depth, completion PC or tuple lands at `monitor_fault`, which masks DAIF and waits indefinitely. Secure synchronous faults before the payload installs its VBAR use a dedicated secure EL1 vector table; its `smc #1` also reaches the EL3 fault landing. A payload which never executes a completion can hold the CPU indefinitely. This profile has no watchdog or timing bound.

예외 종류, 즉시값, 호출 상태, 스택 깊이, 완료 주소 또는 결과 튜플이 예상과 다르면 `monitor_fault`에서 DAIF를 마스크하고 대기한다. TEE가 VBAR를 설정하기 전에는 전용 S-EL1 벡터가 `smc #1`로 EL3 정지 경로에 진입한다. TEE가 완료 명령까지 실행되지 않으면 CPU를 계속 점유할 수 있다. 이 구성의 감시 타이머와 시간 상한은 미구현이다.

## Context ownership · 문맥 소유권

| State / 상태 | EL3 handling / EL3 처리 |
| --- | --- |
| Integer and exception return state | Store `x0…x30`, ELR_EL3 and SPSR_EL3 before calling Rust. Expose the four accepted results and restore `x4…x30`, including LR, and the original resume state. Secure entry clears `x8…x30`. |
| FP/SIMD | Save all 128 bits of `q0…q31`, FPCR and FPSR before calling Rust. Zero the vector registers and FP controls on secure entry and restore every NS value on response or rejection. |
| EL1 control, translation, exception and thread state | Save, initialize for secure entry, and restore SP_EL0, SP_EL1, ELR_EL1, SPSR_EL1, VBAR_EL1, CPACR_EL1, TTBR0/1_EL1, TCR_EL1, MAIR_EL1, AMAIR_EL1, ESR_EL1, FAR_EL1, TPIDR_EL0, TPIDRRO_EL0, TPIDR_EL1, CONTEXTIDR_EL1, AFSR0/1_EL1, PAR_EL1, CNTKCTL_EL1, CSSELR_EL1 and SCTLR_EL1. The assembly uses the same register list for save/initialize/restore. |
| System devices and optional extensions | The pinned S-EL1 binary has no PMU, debug, timer or peripheral users. GICv2 assigns physical timer PPI30 to NS Group 1 during boot. The firmware clears the local exclusive monitor at world transitions. |
| Storage and unsafe boundary | Single-core fixed EL3 stack. Each exception reserves 992 bytes. The secure completion uses the second frame, with 1,984 bytes live before Rust call stack use. Rust borrows fixed immutable arrays within these frames. Assembly owns their allocation and lifetime. The sole inline unsafe Rust operation branches to the EL3 panic landing. |

모니터는 Rust에 진입하기 전에 모든 범용·SIMD 레지스터와 FPCR/FPSR, 예외 복귀 상태를 보관한다. 보안 영역에는 요청 인자만 넘기며 다른 범용·SIMD 값은 초기화한다. 위 표의 EL1 레지스터는 보안 진입 시 초기화하고 비보안 복귀 시 복원한다. 보안 페이로드의 타이머·디버그·PMU·주변장치 사용은 이 빌드 규약 밖에 있다. 예외 프레임은 992바이트이며 최대 두 개가 동시에 존재한다.

Host debuggers can observe `_start`, `monitor_enter_normal`, `monitor_smc_entry`, `monitor_enter_secure`, `monitor_return_normal`, `monitor_bad_handoff` and `monitor_fault`. The three `monitor_enter_*` / `monitor_return_*` handoff labels identify the actual `eret` instructions. Observe the following instruction in the destination world to record completed entry.

호스트 디버거는 위 심볼에서 진입과 복귀를 추적할 수 있다. 인계 심볼은 실제 `eret` 명령에 있으며, 대상 영역에서 다음 명령을 관측해 전환 완료를 기록한다. [Arm TrustZone for Armv8-A](https://developer.arm.com/-/media/Arm%20Developer%20Community/PDF/Learn%20the%20Architecture/TrustZone%20for%20Armv8-A.pdf)
