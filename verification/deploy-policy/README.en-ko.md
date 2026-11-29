# Native IPC deployment policy gate · 네이티브 IPC 배포 정책 검증

## English

Run this developer gate from the repository root in the shared serial verification lane on Linux. It requires the native AArch64 Rust SDK build dependencies, OpenSSL with Ed25519 signing and QEMU with the AArch64 `virt` machine. Supply a fresh output directory.

```sh
python3 verification/deploy-policy/verify.py /tmp/jnox-policy-run-01
```

The gate packages three distinct Rust ELFs, `alpha`, `beta`, and `echo`, with an immutable signing key and generation floor 2. It compiles the two example text policies at generations 2 and 3, checks their named permissions with `inspect` and `diff`, then replaces the same local `installed.policy` file between boots. QEMU exposes that file at `opt/org.jnox/ipc-policy`. Every trial uses a new VM process. The gate verifies the hashes of the kernel and all packaged ELFs before and after each trial.

Each client calls the other client's endpoint and requires `EACCES`. It then sends its own 64-bit word to the echo service. An authorized client checks the complete transformed reply. A denied client requires the exact `EACCES` status. The capture also checks which requests the service actually received and the authenticated generation the kernel reported before either client ran.

| Cold boot | Expected service access |
| --- | --- |
| Alpha only, then beta only | Only the named client's call completes |
| Both allowed, then signed empty policy | Both calls complete, then both return `EACCES` |
| Missing, truncated, oversized, changed signature, untrusted signer | Both return `EACCES`; kernel rejects the policy |
| Trusted signature on wrong package, unknown version, over-ceiling grant or generation below 2 | Both return `EACCES`; kernel rejects the policy |
| Legacy image with static routes, same three ELFs | Both receive correct replies |

The output includes per-boot UART and QEMU diagnostics, compiled policies, the public key, the package, and a compact `result.json`. Private test keys exist only in a temporary directory during fixture creation. This gate measures permission changes across cold boots in the virtual profile. Live replacement, persistent anti-rollback and physical-device behavior require separate evidence.

## 한국어

리눅스의 공용 직렬 검증 환경에서 위 명령을 실행합니다. 네이티브 AArch64 Rust SDK 빌드 도구, Ed25519 서명이 가능한 OpenSSL, AArch64 `virt` 머신을 지원하는 QEMU가 필요합니다. 출력 경로는 새 디렉터리여야 합니다.

`alpha`, `beta`, `echo`를 서로 다른 Rust ELF로 빌드합니다. 커널 패키지에는 신뢰할 공개 키와 최소 정책 세대 2가 들어갑니다. 예제 권한 파일을 세대 2와 3으로 컴파일한 뒤 `inspect`와 `diff`로 허가 이름을 확인합니다. 부팅 사이에 같은 `installed.policy` 파일을 교체하며, QEMU는 이 파일을 `opt/org.jnox/ipc-policy`로 제공합니다. 매 시험 전후 커널과 세 앱의 SHA-256 일치를 확인합니다.

두 앱은 먼저 상대 앱에 호출해 `EACCES`를 확인합니다. 이어서 각자 다른 64비트 요청을 서비스로 보내 허가된 경우 응답값 전체를, 거부된 경우 정확한 오류값을 확인합니다. 서비스 수신 기록과 앱 실행 전 커널이 출력한 활성 세대도 대조합니다.

단독 허가 전환, 동시 허가, 서명된 전체 거부, 정책 누락, 잘림, 과다 길이, 서명 손상, 다른 서명 키, 패키지 불일치, 미지원 버전, 허용 상한 초과, 최소 세대 미달을 각각 콜드 부팅으로 시험합니다. 기존 정적 경로 전용 이미지에서는 같은 세 ELF로 두 요청이 모두 완료되는지 별도 확인합니다.

출력에는 부팅별 UART, QEMU 진단 로그, 컴파일된 정책, 공개 키, 패키지, `result.json`이 남습니다. 시험용 개인 키는 입력 파일을 준비하는 동안에만 임시 디렉터리에 보관합니다. 이 시험은 가상 환경 콜드 부팅 사이의 권한 전환을 검증합니다. 실행 중 교체, 재부팅 간 세대 역행 방지, 실물 장치 동작은 별도 검증 항목입니다.
