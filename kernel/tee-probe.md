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

## Split-phase storage read / 분할 단계 저장소 읽기

Build the opt-in caller from `kernel/` and pair it with the storage-enabled EL3 monitor and S-EL1 payload. Select one Cortex-A72 on the secure virt machine with a 62,500,000 Hz architectural counter. / `kernel/`에서 선택 기능을 빌드한 뒤 저장소 호출을 지원하는 EL3 모니터 및 S-EL1 페이로드와 함께 실행합니다. 보안 virt 머신에서 Cortex-A72 한 코어와 62,500,000 Hz 아키텍처 카운터를 사용합니다.

```sh
cargo build --locked --release --features tee-storage-bench
```

After VERSION succeeds, the caller issues BEGIN (`0xc3004a10`), COMPLETE (`0xc3004a11`), POLL (`0xc3004a12`) and FAIL (`0xc3004a13`). While the first ticket is pending, NS-EL1 computes a 25-byte checksum in private RAM. Its counter stamps and the following busy response witness foreground execution. COMPLETE, POLL and FAIL each retire a matching request after its 1,250,000-tick deadline. A timely FAIL reports an explicit backend I/O error (`-5`). Repeating FAIL on the retired ticket returns `-116`, including while a fresh ticket is live. After the error cases, POLL still reads `0x43464731`. Only the final matching completion installs the public reference word `0x43464732`.

VERSION 성공 후 커널이 BEGIN, COMPLETE, POLL, FAIL을 호출합니다. 첫 요청이 대기 중일 때 NS-EL1은 자체 RAM에서 25바이트 입력의 체크섬을 계산합니다. 카운터 기록과 이어지는 busy 응답으로 비보안 전경 작업을 확인합니다. 1,250,000틱이 지난 요청은 COMPLETE, POLL, FAIL 각각에서 만료 처리됩니다. 기한 내 FAIL은 명시적인 백엔드 I/O 오류(`-5`)를 보고합니다. 종료된 티켓으로 다시 FAIL을 호출하면 새 요청이 진행 중이어도 `-116`을 반환합니다. 오류 처리 후 POLL이 읽는 활성 값은 `0x43464731`이며, 마지막 정상 완료 후에는 공개 참조 값 `0x43464732`를 읽어야 합니다.

Inspect x0–x7 at `jnox_tee_storage_smc` and x0–x3 at `jnox_tee_storage_resume`. UART prints the recorded calls after the timed sequence, followed by `JNOX TEE STORAGE PASS` or a failing case. Timing describes architectural ticks in this virtual run. / `jnox_tee_storage_smc`에서 x0–x7 입력을, `jnox_tee_storage_resume`에서 x0–x3 응답을 확인합니다. 시간 측정이 끝나면 UART가 호출별 기록과 `JNOX TEE STORAGE PASS` 또는 실패한 항목을 출력합니다. 시간 단위는 해당 가상 실행의 아키텍처 카운터 틱입니다.
