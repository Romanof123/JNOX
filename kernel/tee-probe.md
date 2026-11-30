# TEE version probe / TEE 버전 조회

Build and run all three components together on the TrustZone-enabled virtual board. / TrustZone을 활성화한 가상 보드에서 커널·모니터·TEE를 함께 실행합니다. [Full bench, firmware sources and recorded results / 재현 및 검증 기록](../verification/tee-smc/README.md)

From `kernel/`, build with the pinned Rust toolchain. Leave `JNOX_PROFILE` and `JNOX_APP` unset. The initial integration uses `JNOX_BOARD=virt` (the default). / `kernel/`에서 지정된 Rust 버전으로 빌드합니다. `JNOX_PROFILE`과 `JNOX_APP`은 설정하지 않습니다. 첫 연동 보드는 기본값인 `JNOX_BOARD=virt`입니다.

```sh
cargo build --locked --release --features tee-probe
cargo build --locked --release --features tee-probe-diagnostic
```

Load the selected kernel ELF at its linked entry `_start` (`0x40200000`) using the matching J-NOX EL3 monitor and S-EL1 TEE on single-core, TrustZone-enabled QEMU virt. The ordinary opt-in image calls VERSION once at NS-EL1. The diagnostic image calls VERSION, an unknown project ID, VERSION with reserved x1 set, then VERSION again. Both images print the actual x0…x3 for each call, the availability decision and the ordinary `JNOX M1 READY` continuation. A normal build without either feature uses the original boot path. / 단일 코어 TrustZone QEMU virt에서 대응하는 J-NOX EL3 모니터와 S-EL1 TEE를 사용해 선택한 커널 ELF를 `_start`(`0x40200000`)로 인계합니다. 일반 조회 이미지는 NS-EL1에서 VERSION을 한 번 호출합니다. 진단 이미지는 정상 조회, 미등록 ID, 예약 x1이 설정된 조회, 정상 재조회를 실행합니다. 두 이미지 모두 각 호출의 실측 x0…x3, 사용 가능 여부와 기존 부팅 완료 메시지 `JNOX M1 READY`를 출력합니다. 두 기능을 생략하면 기존 부팅 경로를 따릅니다.

`jnox_tee_smc` marks the shared SMC instruction. `jnox_tee_resume` marks the following NS-EL1 instruction before any reply register changes. / `jnox_tee_smc`는 공통 SMC 명령이며 `jnox_tee_resume`는 응답 레지스터를 바꾸기 전의 첫 NS-EL1 복귀 명령입니다.

Run the host checks for exact tuple admission, call order and failure handling from `kernel/`. / `kernel/`에서 다음 명령으로 정확한 응답 검사, 호출 순서, 실패 처리를 호스트에서 확인합니다.

```sh
rustc --edition=2024 --test src/tee_probe.rs -o /tmp/jnox-tee-probe-tests
/tmp/jnox-tee-probe-tests
```
