# J-NOX Secure Monitor

[English](README.md) · 한국어

J-NOX Secure Monitor는 AArch64 EL3에서 실행하는 Rust·어셈블리 런타임 펌웨어입니다. 비보안 J-NOX 커널이 보안 EL1의 J-NOX 신뢰 실행 환경(TEE)에 인터페이스 버전을 질의하면 결과 레지스터 네 개를 돌려주고 원래 호출자를 재개합니다. 이 저장소의 펌웨어는 단일 코어 QEMU 시험 구성을 대상으로 합니다. 독립 통합 시험과 실보드 검증은 별도로 추적합니다.

| 구성 요소 | 단일 코어 시험 구성에서 맡는 역할 |
| --- | --- |
| QEMU와 호스트 시험 도구 | 모니터와 TEE를 담은 플래시를 리셋 영역에 매핑하고, 일반 RAM에 커널 ELF를 적재한 뒤 CPU 0을 EL3 리셋 벡터에서 시작합니다. |
| EL3의 J-NOX Secure Monitor | 고정된 정책에 따라 호출을 검사하고, 두 실행 환경의 CPU 문맥을 보존하며, 호출자에게 결과를 전달합니다. TF-A의 BL31에 해당하는 런타임 역할입니다. |
| 보안 EL1의 [J-NOX TEE](https://github.com/Romanof123/JNOX-TEE) | 버전 서비스와 그 응답을 담당합니다. 초기 시험에서는 시험용 페이로드로 이 역할을 검증할 수 있습니다. |
| 비보안 영역의 J-NOX | 호출을 보내고 결과를 사용합니다. 초기 시험에서는 시험용 호출자를 사용할 수 있습니다. |

시험 환경은 Cortex-A72 한 개와 일반 RAM 128 MiB를 갖춘 QEMU `virt-6.2,secure=on,virtualization=off,gic-version=2`입니다. 이 구성에서 사용하는 VERSION 번호는 OEM fast SMC64 `0xc3004a00`입니다. 이 번호는 시험 구성 내부에서만 할당합니다. 보드 수준 격리와 시간 특성은 선정한 실보드에서 측정해야 합니다.

## 빌드

Rust `aarch64-unknown-none` 표준 라이브러리를 설치한 환경에서 저장소 루트를 기준으로 실행합니다.

```sh
cargo test --lib
cargo build --release --target aarch64-unknown-none --bin jnox-monitor
llvm-objcopy -O binary target/aarch64-unknown-none/release/jnox-monitor monitor.bin
```

ELF의 심볼을 호스트 디버거에서 사용할 수 있습니다. 플래시 오프셋 0에 모니터 바이너리를, `0x20000`에 별도로 링크한 TEE 바이너리를 배치합니다. 커널 진입 주소는 `0x40200000`입니다. [펌웨어 구현 규약](docs/firmware.md)

설계 의무마다 식별자, 독립 시험 방법, 제출할 증거를 정했습니다. M-04는 버전 질의의 왕복 경로를, M-05는 보안 영역으로 전환하지 않고 호출을 거부하는 동작을 다룹니다. 세 이미지의 통합은 커널 저장소의 이슈 #509에서 추적합니다. [한영 설계·검증 계획](docs/design-and-verification.md) · [J-NOX 커널 통합 판정 기준](https://github.com/Romanof123/JNOX/issues/509)

TF-A는 EL3 런타임인 BL31을 포함한 더 넓은 부팅 체인을 문서화합니다. Rusted Firmware-A(RF-A)는 Armv9-A 이상을 대상으로 BL31 역할을 Rust로 구현하는 업스트림 프로젝트입니다. 두 프로젝트의 문서를 아키텍처 참고 자료로 사용합니다. [TF-A 펌웨어 설계](https://tf-a.docs.trustedfirmware.org/en/stable/design/firmware-design.html) · [RF-A 프로젝트 개요](https://www.trustedfirmware.org/blog/rf-a-v020blog/) · [QEMU virt 머신](https://www.qemu.org/docs/master/system/arm/virt.html)

## 라이선스

별도 조건이 명시된 파일을 제외하고, J-NOX Secure Monitor가 직접 작성한 코드·예제·문서는 [MIT 라이선스](LICENSE-MIT)와 [Apache 라이선스 2.0](LICENSE-APACHE) 중 하나를 선택해 사용할 수 있습니다(`MIT OR Apache-2.0`). 제3자 자료에는 원래 라이선스와 고지가 적용됩니다.
