# Direct AArch64 Linux guest baseline

This prerequisite for #501 boots an unchanged Alpine AArch64 Linux kernel in QEMU. A BusyBox shell running as PID 1 reads the kernel release from procfs, runs `uname` and `sha256sum`, prints the result for a fresh host challenge on the PL011 console, then requests poweroff. The same raw `Image` and `initramfs.cpio` are the intended inputs for the JNOX EL2 host trial. [Linux guest issue](https://github.com/Romanof123/JNOX/issues/501) · [Host integration plan](host-plan.en-ko.md)

[Development results / 직접 부팅 개발 시험](evidence/README.md) · [Independent rebuild and two fresh boots / 독립 재빌드·부팅 시험](evidence/independent/README.md)

## Reproduce

Use Linux or WSL, Python 3.8 or later, and `qemu-system-aarch64` with the `virt` machine and TCG. Run from the repository root. For acquisition, use the two named original Alpine v3.23 AArch64 APKs. The commands below show the pinned public distribution paths. An offline copy with the same SHA-256 values works if the distribution mirror rotates the packages.

```sh
mkdir -p intake
curl --fail --location --output intake/linux-virt-6.18.65-r0.apk \
  https://dl-cdn.alpinelinux.org/alpine/v3.23/main/aarch64/linux-virt-6.18.65-r0.apk
curl --fail --location --output intake/busybox-static-1.37.0-r30.apk \
  https://dl-cdn.alpinelinux.org/alpine/v3.23/main/aarch64/busybox-static-1.37.0-r30.apk
printf '%s  %s\n' \
  859ad147c29bf3c6d84a3ff84280aa5c94d890dc37ada31b072d099a8437f8e0 intake/linux-virt-6.18.65-r0.apk \
  44c9abdfb970f398fa72c8382fe2d8808eea16beaf82daf6ac708b92f1b8659e intake/busybox-static-1.37.0-r30.apk | sha256sum --check
```

All remaining steps run offline. Choose fresh output directories. The tool verifies both APKs before reading their contents, extracts the raw Image from Alpine's EFI zboot payload and constructs an uncompressed, deterministic `newc` initramfs from the checked-in `init` and pinned static BusyBox. The #416 Linux-only test established these kernel and userspace inputs and the archive layout. [Baseline #416](https://github.com/Romanof123/JNOX/issues/416)

```sh
tool=verification/linux-guest/baseline.py
python3 "$tool" prepare --intake intake --out linux-package
python3 "$tool" direct --package linux-package --out linux-first
python3 "$tool" direct --package linux-package --out linux-second
python3 "$tool" pair --package linux-package --first linux-first --second linux-second
```

`package.json` identifies the Linux Image, config, static BusyBox, PID 1 script and complete initramfs. Each boot uses a fresh 128-bit challenge. PID 1 hashes its 32 ASCII hex characters without a trailing newline. The observer checks PID, architecture, release, the complete response, Linux's power-down message and QEMU's exit status. Each local run directory receives `launch.json`, `serial.log`, `qemu.stderr` and `result.json`, including the QEMU version and binary hash. `pair` compares each fresh response with the SHA-256 of that run's challenge and rejects the swapped challenges. To check one local capture offline, run `python3 "$tool" replay --package linux-package --run linux-first`. The public record contains measured input hashes and selected observations. Full UART hashes identify individual logs and vary with kernel timestamps and challenge values.

## Distribution and source

The Alpine package index identifies both packages as `GPL-2.0-only`. The pinned packaging recipes list source release archives, patches, configuration, checksums and build commands. The full kernel configuration used here is extracted as `linux-package/config`. This repository supplies the PID 1 script, packaging and verification code. The original APKs and generated binary operands stay in the local output directories. [Linux Alpine recipe at eb378b0](https://gitlab.alpinelinux.org/alpine/aports/-/blob/eb378b0757f36fcd639876eacb9315ef2cb9c075/main/linux-lts/APKBUILD) · [Linux 6.18.65 source](https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git/tag/?h=v6.18.65) · [BusyBox Alpine recipe at 1e823a6](https://gitlab.alpinelinux.org/alpine/aports/-/blob/1e823a60eb85606954b3a5af5f8e5bbd1ea680cf/main/busybox/APKBUILD) · [BusyBox 1.37.0 source](https://busybox.net/downloads/busybox-1.37.0.tar.bz2)

## 한국어

#501의 첫 검증은 Alpine AArch64 커널을 QEMU의 단일 Cortex-A72 CPU에서 직접 부팅한다. PID 1인 BusyBox 셸이 `/proc`에서 커널 버전을 읽고 `uname`으로 확인한 뒤, 부팅마다 새로 받은 128비트 챌린지 문자열을 `sha256sum`으로 계산한다. 게스트는 시리얼 콘솔에 PID, 아키텍처, 커널 버전과 계산 결과를 출력하고 전원을 끈다. JNOX EL2 호스팅 시험에서는 이 시험에서 생성한 동일한 `Image`와 `initramfs.cpio`를 사용한다. [호스팅 시험 설계](host-plan.en-ko.md)

위 명령을 저장소 루트에서 실행한다. Alpine 원본 APK 두 개의 SHA-256으로 출처를 고정한다. 같은 파일이 이미 있으면 다운로드를 생략하고 `prepare`부터 오프라인으로 진행할 수 있다. 패키지와 실행 출력에는 새 경로를 지정한다. `direct`를 두 번 실행하면 각 로컬 출력 폴더에 원본 `serial.log`와 `result.json`이 생긴다. `pair`는 각 부팅의 새 챌린지로 응답 해시를 계산해 대조하고 챌린지를 서로 바꾸면 두 응답이 모두 거부되는지 검사한다. 한 번의 로컬 부팅 기록은 `replay`로 재검사한다. 공개 기록에는 입력 해시와 관측 요약이 담긴다. UART 전체 해시는 커널 타임스탬프와 챌린지에 따라 실행마다 달라진다.

Alpine 패키지 인덱스는 Linux와 BusyBox 두 패키지의 라이선스를 `GPL-2.0-only`로 표시한다. 위의 버전 고정 빌드 레시피에서 소스·패치·설정·검사합을 확인할 수 있다. APK 원본과 생성한 커널·initramfs 바이너리는 로컬에 보관한다.
