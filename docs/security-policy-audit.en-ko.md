# IPC policy operator status and denied calls / IPC 정책 운영 상태와 거부 기록

REQ-011 · DES-007 · VER-011 · [Issue #496](https://github.com/Romanof123/JNOX/issues/496) · [External boot policy #494](deployable-security-policy.en-ko.md)

## Operator interface / 운영자 인터페이스

The three-slot external-policy profile can assign one package slot permission to read the kernel's policy and audit state. The immutable package selects the observer separately from every call route. Omitting the grant leaves every app without observation rights. The kernel checks the current caller before interpreting a query. A successful read leaves every route, denial record and service state unchanged.

외부 정책을 쓰는 3슬롯 프로파일에서는 패키지가 지정한 한 슬롯만 운영 상태를 조회한다. 운영자 지정은 IPC 호출 권한과 별개다. 관찰 권한을 지정하지 않으면 어떤 앱도 조회할 수 없다. 커널은 질의 내용보다 먼저 현재 실행 슬롯의 권한을 확인한다.

SVC 213 returns a signed status in x0 and four words in x1–x4. The input is a selector in x0 and an event sequence in x1 (zero for other selectors). An unauthorized caller receives EACCES. An unknown selector or nonzero reserved argument returns EINVAL for the operator.

| Selector / 선택자 | Returned words / 반환값 |
| --- | --- |
| 0, state | Reason, accepted generation, three route masks packed in low-to-high bytes by caller slot, zero. Reason zero denotes active. On restriction, generation and routes are zero. |
| 1, package | Four little-endian words of the 32-byte package identity pinned by the kernel. |
| 2, counters | Capacity (8), oldest retained sequence, newest retained sequence, lost count. Both sequence bounds are zero before the first denial. |
| 3, denial | Sequence, kernel caller slot, target slot, IPC operation (21 for synchronous call). An absent, evicted or zero sequence returns ENOENT. |

The restricted reasons are 1 for unavailable firmware input, 2 for invalid length, 3 for format, 4 for public-key format, 5 for failed authentication, 6 for a generation below the floor, 7 for a package mismatch and 8 for a route outside the package ceiling. Query 1 always describes the installed package. It never takes the identity from a rejected sidecar.

조회 0은 실제 적용 세대와 호출자별 경로 비트를 내보낸다. 제한 상태에서는 세대와 경로가 0이고 첫 단어가 원인을 나타낸다. 순서대로 펌웨어 입력 불가(1), 길이(2), 형식(3), 검증 키 형식(4), 인증(5), 최소 세대 미달(6), 패키지 불일치(7), 경로 상한 초과(8)다. 조회 1은 커널 패키지에 고정한 식별값을 반환한다.

## Retention and scope / 보존 범위

After an ordinary synchronous call returns EACCES at kernel entry, record the actual caller and requested target. Event numbers start at 1 for each boot. The fixed eight-entry ring keeps the latest denials, incrementing a saturating 64-bit loss counter on each eviction. After sequence exhaustion, the ring retains its final eight entries and counts further denials as lost. Recording performs constant work without allocating, blocking or reporting a failure to the IPC decision. Queries copy register words only. Payload words, pointers, return tokens and signing material have no fields in an event.

커널이 동기 호출을 거부한 직후 실제 호출자와 대상만 기록한다. 부팅마다 순번은 1에서 시작하며 최근 8개를 보관한다. 덮어쓰거나 순번 상한에 도달해 담지 못한 건수는 64비트 포화 카운터로 집계한다. 조회는 읽기 전용이며 읽는 동안 이벤트가 제거되지 않는다. 앱의 요청 본문, 포인터, 서명 자료는 기록하지 않는다. 버퍼 포화는 승인·거부 판단에 영향을 주지 않는다.

## Verification trace / 검증 추적

The development campaign exercised slot 1 as operator; an independent campaign assigned slot 0, used a separate guest probe and booted four new guests. Both compared actual service delivery with the effective policy before and after log saturation. 개발 시험과 독립 시험에서 운영 권한을 서로 다른 앱에 부여하고 실제 기록·권한 거부·서비스 응답을 대조했다. [Development / 개발 검증](../verification/deploy-policy/evidence/audit-development/README.en-ko.md) · [Independent verification / 독립 검증](../verification/deploy-policy/evidence/audit-independent/README.md)

Add `--policy-audit 1` to the signed three-slot build command to grant the beta application operator access. The packager binds that slot into the package identity manifest (schema 2). A package without a reader uses the original schema 1. In an AArch64 Rust application enable the `policy-audit` feature on `jnox-native`, call `policy_audit::status()` and `package_identity()`, then use `counters()` and `denial(sequence)` to inspect the retained window. A concurrent eviction may return ENOENT. Compare the identity, generation and edge masks with `tools/service_policy.py inspect` for the selected artifact. [Policy CLI / 정책 CLI](deploy-policy-cli.en-ko.md)

운영 권한은 패키지 생성 시 `--policy-audit SLOT`으로 고정한다. 이 슬롯은 패키지 신원 해시에 포함된다. Rust SDK의 `policy-audit` 기능을 켠 뒤 상태·패키지 신원·보존 구간·개별 순번을 조회한다. 아래 명령은 두 발신자의 거부를 11회 발생시키고 두 개의 유효 정책과 두 제한 부팅에서 권한·손실·정상 호출 결과를 대조한다.

```sh
flock "$JNOX_LAB_ROOT/run.lock" python3 verification/deploy-policy/verify_audit.py "$NEW_OUT" --generation 13
```

The host-model cases cover unauthorized reads, reserved selectors, effective and restricted status, package byte order, mixed callers, overwritten sequences, and sequence/loss saturation. The development guest matched the selected host artifact, observed real denials by two native clients past eight events, denied two unauthorized observers and completed an authorized service call after saturation. [Development measurements / 개발 측정](../verification/deploy-policy/evidence/audit-development/README.en-ko.md)

호스트 모델은 조회 권한, 상태·패키지 바이트 순서, 호출자별 기록, 오래된 순번과 포화 처리를 검사했다. AArch64 개발 게스트 4회에서 실제 정책과 보고값, 두 앱의 거부 11건, 무권한 조회 실패 및 포화 뒤 정상 응답을 대조했다.
