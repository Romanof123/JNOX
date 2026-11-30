# J-NOX TEE

[English](README.md) · 한국어

J-NOX TEE는 Arm AArch64의 Secure EL1에서 실행하는 Rust 펌웨어 페이로드입니다. 첫 서비스는 EL3 모니터를 통해 J-NOX 커널에 인터페이스 버전 1.0을 반환합니다. [J-NOX 운영체제](https://github.com/Romanof123/JNOX)

**구현 확인.** WSL에서 Rust 1.95.0으로 독립 ELF를 빌드했고 호스트 단위 시험 2개를 통과했습니다. 진입점은 `0x20000`이며 읽기·실행 세그먼트 하나가 `[0x20000,0x21000)`을 차지합니다. QEMU 통합 결과와 독립 검증 판정은 상위 이슈에서 추적합니다. 실물 보드 검증은 남아 있습니다.

## 첫 번째 목표

벤치는 Cortex-A72 한 개와 QEMU `virt-6.2,secure=on`을 사용합니다. EL3는 OEM fast SMC64 번호 `0xc3004a00`과 정수 인자 일곱 개를 원형대로 전달합니다. TEE는 인자가 모두 0이면 `(0,1,0,0)`, 하나라도 0이 아니면 `(-2,0,0,0)`을 반환합니다. 미등록 번호는 모니터가 거부합니다.

합격하려면 보안 영역 진입과 복귀, 정상·거부 호출의 정확한 반환값, 호출과 무관한 상태의 보존, 호출 실행량의 상한을 기록해야 합니다. 계획서에는 결함 처리 책임과 독립 검증자가 직접 관측할 항목을 명시했습니다. [설계·검증 계획](docs/design-verification.md) · [J-NOX 통합 이슈 #509](https://github.com/Romanof123/JNOX/issues/509)

## 빌드와 시험

Rust/Cargo 1.95.0, `aarch64-unknown-none` 타깃, Python 3과 rust-objcopy, llvm-objcopy 또는 aarch64-linux-gnu-objcopy 중 하나가 필요합니다. 저장소 루트에서 실행합니다.

```sh
cargo test --locked --offline --lib
python3 tools/build.py
```

호스트 시험은 예약 레지스터 일곱 개의 모든 비트를 하나씩 검사합니다. 빌드 산출물은 `target/aarch64-unknown-none/release/`의 ELF `jnox-tee`, 링크 맵 `jnox-tee.map`, 플래시 이미지 `jnox-tee.bin`입니다. 보안 플래시 오프셋 `0x20000`에 이미지를 배치하고 모니터는 별도로 적재합니다. 진입점, 완료 명령, 스택과 벡터의 주소는 연동 규약에 명시했습니다. [페이로드 아키텍처 경계](docs/design-verification.md#payload-architecture-boundary--페이로드-아키텍처-경계)

## 호환 범위

먼저 버전을 명시한 J-NOX 전용 인터페이스를 정의합니다. 이후 GlobalPlatform Client API와 Internal Core API의 개별 기능, 또는 OP-TEE 연동 범위를 별도로 선정할 수 있습니다. 선정한 기능마다 규약과 시험이 필요합니다. 실물 보드 적격성 확인과 인증 평가는 제품 구성과 독립적인 증거를 확보한 뒤 다룹니다.

## 라이선스

별도 조건이 명시된 파일을 제외하고, J-NOX TEE가 직접 작성한 코드·예제·문서는 [MIT 라이선스](LICENSE-MIT)와 [Apache 라이선스 2.0](LICENSE-APACHE) 중 하나를 선택해 사용할 수 있습니다(`MIT OR Apache-2.0`). 제3자 자료에는 원래 라이선스와 고지가 적용됩니다.
