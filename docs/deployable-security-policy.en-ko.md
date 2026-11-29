# Deployable security policy / 별도 배포 보안 정책

REQ-011 · DES-007 · VER-011 · [Acceptance #494](https://github.com/Romanof123/JNOX/issues/494)

## Boot contract / 부팅 계약

The first profile controls synchronous IPC between two ordinary native clients and one service on AArch64 QEMU virt. The kernel package fixes the identities and slots of the three executable images, the trusted verification key, the approved package identity and the maximum permitted routes. A system integrator can change a subset of those routes after deployment by installing a separately authenticated policy. The two client binaries, service binary and kernel stay byte-identical between the policy trials.

The integration host supplies one bounded external file as the firmware configuration item `opt/org.jnox/ipc-policy`. The kernel reads and validates the complete input before launching ordinary applications. Missing data, a bad signature, a mismatched package identity, unacceptable versions, unsupported permissions and unusable encodings yield a restricted configuration with no policy-controlled routes. A valid policy installs its route set as a unit. Boot diagnostics must distinguish the effective policy or restricted state without exposing signing secrets. Package the private signing key separately from the guest and its release artifacts.

Firmware delivery is the transport for this virtual profile. Selection from a production filesystem, persistent anti-rollback state, hardware root of trust and runtime replacement of existing grants need additional integration and verification. Keep any immutable minimum revision distinct from the highest revision previously installed. [Product security concept](safety-security-concept.en.md)

The v1 file is 128 bytes. Its 64-byte canonical body binds the generation, the SHA-256 digest of the package identity manifest, and each client slot's permitted IPC destinations. A 64-byte Ed25519 signature authenticates the body. The host signs using a separate private key. The guest uses the pinned public key, strict signature verification, the package route ceiling, and an immutable minimum generation. An older valid signature at or above this floor remains acceptable after a newer file has booted. [Operator commands and examples](deploy-policy-cli.en-ko.md)

두 일반 앱과 서비스 하나 사이의 동기 IPC 경로를 첫 대상으로 한다. 앱과 서비스의 신원, 검증 키, 정책이 허용할 수 있는 최대 범위를 OS 패키지에 고정한다. 운영자는 별도 인증 정책 파일을 배포해 이 범위 안에서 실제 IPC 권한을 조정한다. QEMU에서는 게스트 밖 파일을 펌웨어 경로로 전달한다. 전체 파일을 검사한 뒤 한 번에 적용하며 누락되거나 잘못된 파일은 정책 대상 경로를 모두 닫는다. 실제 저장장치에서의 설치, 이전 승인 버전으로의 되돌림 방지, 재부팅 없는 권한 회수는 별도 검증 대상이다.

v1 파일은 정책 본문 64바이트와 Ed25519 서명 64바이트를 담는다. 본문은 정책 세대 번호, 앱 이름·슬롯·ELF 해시와 최대 허용 경로를 식별하는 SHA-256 값, 실제 허용 경로를 묶는다. 부팅 때 검증하는 최소 세대 번호는 패키지에 고정된다. 예전에 서명한 파일도 이 최소값을 만족하면 다시 사용할 수 있다. [작성·서명·조회 예제](deploy-policy-cli.en-ko.md)

## Acceptance / 인수 기준

- Boot the same OS and applications under policies that yield different allow/deny decisions for each client. Match both the client return and the service's observed requests to the expected results.
- Boot with the file missing, modified, signed by an untrusted key, bound to another package or older than the configured minimum. Check that the affected clients cannot invoke the service.
- Preserve local input and outcome evidence, link independently reproduced measurements to the tested public source tree, and report the limits of the virtual transport and rollback protection.

두 앱 각각에 대해 정책 파일만 바꿔 허용과 거부가 달라지는 것을 확인한다. 클라이언트의 호출 결과와 서비스가 실제 수신한 요청을 함께 대조한다. 정책이 손상되거나 다른 패키지용이면 안전 제한 상태로 진입하는지 확인한다.
