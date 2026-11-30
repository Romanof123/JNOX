# JNOX guest image / JNOX 게스트 이미지

The direct boot and the EL2 host trial use the **same `kernel.elf`**. The normal JNOX native package embeds the existing Rust sensor application in that kernel. Build it once from the repository root on Linux or WSL. Choose a new output directory.

직접 부팅과 EL2 호스트 시험에는 **동일한 `kernel.elf`**를 사용한다. 일반 JNOX 네이티브 패키지가 기존 Rust 센서 앱을 이 커널에 포함한다. Linux 또는 WSL에서 저장소 루트를 기준으로 새 출력 디렉터리에 한 번 빌드한다.

```sh
python3 verification/native-hypervisor/package_guest.py /tmp/jnox-hv-guest
cd /tmp/jnox-hv-guest
sha256sum app.elf kernel.elf
cat guest.json
```

`guest.json` records the app and kernel SHA-256 digests, the ELF entry and load regions, the packaged arguments and the expected workload results. `native/manifest.json` records the normal native package configuration and compiler versions. The packaging script uses `sdk/native-aarch64/build-rust.sh` and `tools/build_native_el0.py --board virt`.

`guest.json`에는 앱과 커널의 SHA-256 해시, ELF 진입 주소와 적재 영역, 패키징된 인자와 작업 기댓값이 들어 있다. `native/manifest.json`에는 네이티브 패키지 설정과 컴파일러 버전이 들어 있다. 패키징 스크립트는 `sdk/native-aarch64/build-rust.sh`와 `tools/build_native_el0.py --board virt`를 호출한다.

The single guest CPU starts at EL1 at IPA `0x40200000`. The guest enables its stage-1 MMU, loads the application and enters EL0. The application receives `/bin/app sum 240 256 jnox-el2`. It sums bytes 240 through 255, yields through the SDK every four samples, checks its saved values after each yield and returns status `43` after the sum matches `3960`. The guest kernel emits `NATIVE EL0 ELF <app SHA-256>` and `NATIVE EL0 EXIT 43` on its PL011 console and parks with `WFE`. The UART output reports the actual exit status. The sensor keeps its sample count, sum and yield count in its own writable memory.

단일 게스트 CPU가 EL1에서 IPA `0x40200000`으로 진입한다. 게스트 커널은 1단계 MMU를 활성화한 뒤 앱을 적재하고 EL0로 전환한다. 앱은 `/bin/app sum 240 256 jnox-el2`를 받아 240부터 255까지의 바이트를 합산한다. 네 샘플마다 SDK를 통해 실행권을 양보하고 복귀할 때마다 저장한 값을 확인한다. 합계가 `3960`과 일치하면 `43`을 반환한다. 게스트 커널은 PL011 콘솔에 `NATIVE EL0 ELF <앱 SHA-256>`와 `NATIVE EL0 EXIT 43`을 출력하고 `WFE`로 대기한다. UART 출력으로 실제 종료 상태를 확인할 수 있다. 샘플 수와 합계, 실행권 양보 횟수는 앱의 쓰기 가능 메모리에 기록된다.
