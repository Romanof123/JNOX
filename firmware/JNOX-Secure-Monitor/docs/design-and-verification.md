# EL3 design and verification plan · EL3 설계·검증 계획

[English overview](../README.md) · [한국어 개요](../README.ko.md)

The single-core QEMU monitor implementation follows the [firmware contract](firmware.md). The table below defines acceptance evidence for each requirement and configuration. 단일 코어 QEMU 모니터는 [펌웨어 규약](firmware.md)을 구현한다. 아래 표는 각 요구사항과 시험 구성에 필요한 판정 증거를 정의한다.

## Firmware boundary · 펌웨어 경계

In the traditional AArch64 TF-A flow, BL1 and BL2 precede the resident EL3 runtime (BL31). BL2 prepares the images and handoff. BL32 is the optional secure payload and BL33 the non-secure image. The J-NOX fixture runs its EL3 monitor directly from reset. The host provides flash containing the monitor and TEE and loads the non-secure kernel ELF into RAM. Authenticated boot, key provisioning, PSCI conformance and production qualification are separate scopes. [TF-A design](https://tf-a.docs.trustedfirmware.org/en/stable/design/firmware-design.html) · [RF-A upstream BL31 project](https://www.trustedfirmware.org/blog/rf-a-v020blog/)

전통적인 AArch64 TF-A 부팅 경로에서는 BL1과 BL2를 거쳐 상주 EL3 런타임인 BL31에 진입한다. BL2가 이미지와 인계 정보를 준비한다. BL32는 선택적 보안 페이로드이고 BL33은 비보안 이미지다. J-NOX 시험 구성에서는 EL3 모니터가 리셋 벡터에서 실행된다. 호스트는 모니터와 TEE를 담은 플래시를 제공하고 일반 RAM에 비보안 커널 ELF를 적재한다. 인증 부팅, 키 프로비저닝, PSCI 적합성, 양산 적격성은 별도 범위다.

The first profile trusts the bench operator, pinned images, loader and platform configuration to protect EL3 and secure memory, including against other bus masters. Non-secure inputs are untrusted. The monitor treats even a TEE reply as valid only during the matching active transaction. A later board review must establish who owns reset, memory attribution, DMA and interrupt routing on that board.

첫 프로필은 시험 운영자와 고정된 이미지, 로더, 플랫폼 설정을 신뢰한다. 플랫폼은 다른 버스 마스터의 접근까지 고려해 EL3 및 보안 메모리를 보호해야 한다. 비보안 입력은 검증 대상이다. TEE의 응답도 진행 중인 해당 요청과 일치할 때만 수락한다. 후속 실보드 검토에서는 리셋, 메모리 보안 속성, DMA, 인터럽트 라우팅을 누가 설정하는지 확인한다.

## First service contract · 첫 서비스 규약

The J-NOX-only interface is one synchronous, register-only `VERSION` call on one core. The standalone fixture assigns OEM fast SMC64 ID `0xc3004a00` to this call and `0xc3004a01` to secure completion. Every other non-secure ID returns unsupported without entering the TEE. A multi-owner monitor would need separate dispatchers for its other services. The tuples contain public results in `x0…x3`, with signed status in 64-bit two's complement.

J-NOX 전용 인터페이스는 단일 코어에서 레지스터로만 주고받는 동기식 `VERSION` 호출 하나다. 이 독립 시험 구성에서 OEM fast SMC64 `0xc3004a00`은 질의, `0xc3004a01`은 보안 영역의 완료 번호다. 다른 비보안 호출은 보안 영역에 진입하지 않고 미지원으로 반환한다. 여러 소유자의 서비스를 제공하는 플랫폼에서는 소유자별 디스패처가 필요하다. 공개 결과 튜플은 `x0…x3`에 반환하며 상태 코드는 64비트 2의 보수로 표현한다.

| Input / 입력 | Expected owner and public reply / 담당 구성 요소와 공개 응답 |
| --- | --- |
| Enabled `VERSION` ID in `x0`, `x1…x7 = 0` / 활성화된 ID와 예약 인자 0 | TEE returns interface version 1.0 through EL3 / TEE가 EL3를 통해 버전 1.0 반환: `(0, 1, 0, 0)` |
| Unassigned function in the selected J-NOX owner namespace / J-NOX 소유자 영역 내 미등록 함수 | EL3 rejects before TEE entry / TEE 진입 전에 EL3가 거부: `(-1, 0, 0, 0)` |
| Enabled `VERSION` with a nonzero reserved argument / 활성화된 ID와 0이 아닌 예약 인자 | TEE rejects without changing service state / TEE가 서비스 상태 변경 없이 거부: `(-2, 0, 0, 0)` |

EL3 must preserve the agreed non-result context, export only the four public results and permit at most one outstanding call. The fast-call designation supplies no timing bound. Shared memory, pointers, sessions, dynamic allocation and additional services are deferred. A future interoperability milestone must name a standard, revision and test peer before claiming compatibility.

EL3는 약정한 결과 외의 호출자 문맥을 보존하고 네 개의 공개 값만 전달하며 동시 처리 요청을 하나로 제한해야 한다. fast-call이라는 분류 자체는 시간 한계를 보장하지 않는다. 공유 메모리, 포인터, 세션, 동적 할당, 추가 서비스는 후속 범위다. 표준 호환 여부는 대상 표준, 리비전, 시험 상대를 정한 뒤 별도 단계에서 판정한다.

## Safety policy and Rust boundary · 안전 정책과 Rust 경계

A trusted platform profile selects the allowed services and response to a runtime fault before boot. It cannot relax caller validation, separation of contexts or range checks. A malformed handoff prevents transfer to either lower world. The J-NOX dispatcher rejects unknown functions within its assigned namespace in bounded time. On an unexpected transition, the default is to stop in trusted EL3. A platform may choose to disable TEE service until trusted cold boot and resume J-NOX only after verifying that its saved non-secure context is intact and its safety case explicitly permits continued operation. A platform must separately establish how it detects a payload that never returns. Setting a caller-side timeout alone cannot recover control of the CPU.

신뢰하는 플랫폼 프로필은 허용 서비스와 런타임 고장 대응을 부팅 전에 결정한다. 호출자 검증, 문맥 분리, 범위 검사는 완화할 수 없다. 인계 정보가 유효하지 않으면 하위 실행 영역으로 제어를 넘기지 않는다. J-NOX 디스패처는 자신에게 할당된 영역의 미등록 함수를 정해진 시간 안에 거부한다. 예상 밖 전이가 발생하면 기본 동작은 신뢰된 EL3에서 정지하는 것이다. 플랫폼의 안전 분석이 계속 운전을 허용하고 저장한 비보안 문맥의 무결성을 확인한 경우에만 TEE를 신뢰된 콜드 부팅까지 비활성화하고 J-NOX를 재개하는 방식을 선택할 수 있다. 복귀하지 않는 페이로드를 어떻게 감지할지는 별도 입증 대상이다. 호출자 타임아웃만으로 CPU 제어권을 회수할 수는 없다.

Plan a Rust `#![no_std]` core with fixed storage, bounded control flow and a defined panic path. Isolate assembly, MMIO, register access and context exchange behind narrow interfaces. For each `unsafe` block and assembly entry/exit path, record the owner, caller preconditions, preserved state, memory and aliasing assumptions, register effects and a paired review or test. The platform review must decide which architectural state is saved or disabled, including optional CPU extensions.

Rust 핵심부는 `#![no_std]`, 고정 저장공간, 상한이 있는 제어 흐름, 정의된 패닉 처리를 사용하도록 설계한다. 어셈블리, MMIO, 레지스터 접근, 문맥 교환은 좁은 인터페이스에 둔다. 각 `unsafe` 블록 및 어셈블리 진입·복귀 경로마다 책임자, 호출 전제, 보존 상태, 메모리·별칭 가정, 레지스터 영향, 대응하는 검토 또는 시험을 기록한다. 선택적 CPU 확장을 포함해 어떤 아키텍처 상태를 보존하거나 비활성화할지는 플랫폼 검토에서 정한다.

## Acceptance and evidence · 판정과 증거

The kernel's parent integration gate connects the following failure scenarios to system requirements and monitor tests. / 커널 통합 이슈를 기준으로 고장·위협 시나리오, 시스템 요구사항, 모니터 시험을 연결한다. [J-NOX integration gate #509](https://github.com/Romanof123/JNOX/issues/509) · [Pinned system requirements](https://github.com/Romanof123/JNOX/blob/c6c78d5619b0533fde44123ded132eea1e55bbca/docs/requirements.en.md)

| Scenario / 시나리오 | Parent requirement / 상위 요구사항 | Planned checks / 검증 항목 |
| --- | --- | --- |
| TH-01: a malformed request or stale context exposes another world's memory or CPU state. / 잘못된 요청 또는 오래된 문맥으로 다른 영역의 메모리·CPU 상태가 노출된다. | REQ-001, spatial isolation / 공간 격리 | M-01, M-02, M-04, M-05, M-06, M-07 |
| HZ-01: an unexpected transition or stalled payload delays a safety-relevant non-secure task. / 예상 밖 전이 또는 페이로드 정지로 안전 관련 비보안 태스크가 지연된다. | REQ-002, temporal isolation and bounded interference / 시간 격리·간섭 상한 | M-02, M-03, M-07 |

| ID | Planned check / 예정된 시험 | Evidence to retain / 보관할 증거 |
| --- | --- | --- |
| M-01 | Pin the AArch64 QEMU `virt,secure=on` single-CPU configuration and placement. Specify a direct handoff to J-NOX at NS-EL1 with the MMU and D-cache off. Verify entry before the kernel can change that state. Reject an inconsistent map before lower-world entry. / 단일 CPU QEMU 설정과 이미지 배치를 고정한다. 비보안 EL1에서 MMU와 데이터 캐시를 끈 채 J-NOX로 직접 인계하고 커널이 상태를 바꾸기 전에 관측한다. 배치가 잘못되면 하위 영역 진입 전에 거부한다. | Loader and image hashes, machine flags, memory map, EL3 and NS-EL1 entry traces, observed `SCTLR_EL1.M=0` and `SCTLR_EL1.C=0`, rejected-handoff trace. / 로더·이미지 해시, 머신 옵션, 메모리 맵, EL3·비보안 EL1 진입 추적, 두 제어 비트의 0 관측값, 인계 거부 기록. |
| M-02 | Audit policy, ABI, ownership and privileged code. Address FP/SIMD emitted by the J-NOX compiler. Preserve the live vector registers and FP control/status across world switches, or describe an alternative contract and verify it covers the exact kernel, monitor and TEE binaries. / 정책·ABI·상태 소유권·특권 코드를 검토한다. J-NOX 컴파일러가 생성하는 FP/SIMD 명령을 고려해 영역 전환 전후에 사용 중인 벡터 레지스터와 FP 제어·상태를 보존하거나, 세 이미지 전체에 적용되는 대체 규약을 명시하고 검증한다. | Signed-off register matrix covering V0–V31, FPCR and FPSR, build flags, independent review of final machine code, register-preservation probes or evidence enforcing the alternative. / V0–V31·FPCR·FPSR를 포괄하는 합의표, 빌드 옵션, 최종 기계어의 독립 검토, 레지스터 보존 시험 또는 대체 규약의 강제 근거. |
| M-03 | Inspect paths for nesting, fault handling, bounded loops and stack use. Check the selected fault policy with controlled test inputs. / 중첩, 고장 처리, 반복 횟수 및 스택 상한을 검토하고 통제된 시험 입력으로 선택한 고장 정책을 확인한다. | Path and stack budgets, fault disposition trace, payload timeout assumptions. / 경로·스택 상한 근거, 고장 처리 기록, 페이로드 시간 제한 가정. |
| M-04 | An independently built non-secure caller issues the version call. A separate secure test payload returns 1.0. Observe the original caller resume with exactly the agreed tuple. / 독립적으로 빌드한 비보안 호출자와 별도의 보안 시험 페이로드로 버전 1.0 왕복 및 원래 호출자의 정확한 응답 수신을 관측한다. | Host-side transition trace identifying the non-secure caller, EL3 and S-EL1, exactly one secure service entry, raw caller result and preserved-register canaries. / 세 실행 위치를 식별한 호스트 전이 추적, 보안 서비스 진입 1회, 호출자 원시 응답, 보존 레지스터 표식. |
| M-05 | The fixture caller sends an unassigned function number routed to the selected J-NOX owner. Require the unsupported tuple, zero additional secure entries, unchanged payload state and unchanged caller canaries outside the result tuple. Repeat the valid call afterwards. / 시험 호출자가 J-NOX 소유자로 전달되는 미등록 함수 번호를 보낸다. 오류 튜플, 추가 보안 진입 0회, 페이로드 상태와 결과 외 호출자 표식의 보존을 확인한 뒤 정상 호출을 반복한다. | Frozen owner and function number, independent state and entry-count snapshots before and after rejection, ordered trace for all three calls. / 확정한 소유자·함수 번호, 거부 전후 상태·진입 횟수의 독립 스냅샷, 세 호출의 순서 기록. |
| M-06 | Boot actual J-NOX directly at NS-EL1 with the versioned TEE. The ordinary boot check makes one allowed `VERSION` call and resumes. In a separate boot, a diagnostic build of the same J-NOX kernel uses the same kernel SMC wrapper for valid → project-routed unknown → invalid reserved argument → valid. / 실제 J-NOX를 비보안 EL1에서 직접 부팅하고 지정한 TEE와 연결한다. 일반 부팅에서는 허용된 버전 질의 한 건을 수행하고 복귀한다. 같은 J-NOX 커널의 별도 진단 빌드를 부팅하여 동일한 커널 SMC 래퍼로 정상 → 프로젝트 영역의 미등록 함수 → 예약 인자 오류 → 정상 순서로 호출한다. | Record separate boot traces and kernel build IDs, the common wrapper revision, all firmware hashes, tuples, preservation checks and S-EL1 payload entry deltas (ordinary: 1, diagnostic: 1/0/1/1), counting entry before argument validation. Preserve independent verdicts and clean reruns. / 두 부팅의 추적·커널 빌드 ID, 공통 래퍼 리비전, 전체 이미지 해시, 결과 튜플·문맥 보존 검증, 인자 검사 전 S-EL1 페이로드 진입 증가량(일반 1, 진단 1/0/1/1), 독립 판정 및 재실행 기록. |
| M-07 | Choose a board, establish its boot and isolation contract and rerun accepted cases. Measure EL3 and end-to-end latency separately with a documented counter and workload. / 보드 선정 후 부팅·격리 규약을 확인하고 앞선 사례를 재시험한다. 카운터와 부하를 명시해 EL3 및 종단 간 지연을 각각 측정한다. | Board revision, firmware hashes, security configuration, raw captures and timing units. Any worst-case claim needs a separate bound and assumptions. / 보드 리비전, 펌웨어 해시, 보안 설정, 원시 캡처와 시간 단위. 최악 시간 보장에는 별도 상한과 가정이 필요하다. |

The independent verifier should derive expectations from the reviewed ABI and inspect external observations alongside the caller's result. A monitor success string alone cannot establish a world switch. Keep fixture-only, integrated QEMU and physical-board evidence separately identified. QEMU documents `secure=on` as the option that enables TrustZone emulation on `virt`. [QEMU virt machine options](https://www.qemu.org/docs/master/system/arm/virt.html)

독립 검증자는 검토한 ABI로부터 기대값을 정하고 호출자 결과와 외부 관측값을 함께 대조한다. 모니터의 성공 문자열만으로는 실행 영역 전환을 입증할 수 없다. 시험용 이미지 결과, 실제 구성 요소를 통합한 QEMU 결과, 실보드 결과에 각각 출처를 표시한다. QEMU 문서에서 `secure=on`은 `virt`의 TrustZone 에뮬레이션을 활성화하는 옵션이다.
