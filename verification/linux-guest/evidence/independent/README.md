# Independent direct Linux boot / Linux 직접 부팅 독립 검증

Two offline builds from Git tree `3bb7dc5c68801938e534e00953e2db6c22977b7f` produced identical kernel Images, initramfs archives, kernel configs, static BusyBox binaries and package manifests. Each build supplied a separate QEMU boot. Both kernel banners identified Linux `6.18.65-0-virt`. The kernel started `/init`, and BusyBox PID 1 reported `aarch64` with the same release. A separate console check compared each guest response with GNU `sha256sum` over the challenge printed in that boot's kernel command line. Both matched. PID 1 requested poweroff, Linux printed `reboot: Power down`, and both QEMU processes exited with status zero. The paired replay rejected each capture against the other boot's challenge. [Measured results](results.json) · [Public source commit](https://github.com/Romanof123/JNOX/commit/96021d78d39abfe55170eca5ca4891d9213ee318)

### Reproduction / 재현

Run these commands in Bash from a repository containing the public source commit. Put the two pinned Alpine APKs in `intake/`. The commands use fresh local outputs and run the two VMs in sequence. [APK names and hashes](../../README.md)

공개 커밋이 있는 저장소의 `intake/` 디렉터리에 지정된 Alpine APK 두 개를 넣은 다음, 저장소 루트에서 아래 명령을 Bash로 실행한다. `cmp`가 두 패키지의 파일을 비교한다. `direct`가 각 패키지를 순서대로 부팅하고 마지막 `pair`가 두 응답과 교환한 챌린지를 검사한다.

```bash
set -euo pipefail
intake=$(realpath intake)
run=$(mktemp -d)
mkdir "$run/src"
rev=96021d78d39abfe55170eca5ca4891d9213ee318
test "$(git rev-parse "$rev^{tree}")" = 3bb7dc5c68801938e534e00953e2db6c22977b7f
git archive "$rev" | tar -x -C "$run/src"
tool="$run/src/verification/linux-guest/baseline.py"
for id in a b; do
  python3 "$tool" prepare --intake "$intake" --out "$run/package-$id"
done
for file in Image config busybox.static initramfs.cpio package.json; do
  cmp "$run/package-a/$file" "$run/package-b/$file"
done
for id in a b; do
  boot="$run/boot-$id"
  python3 "$tool" direct --package "$run/package-$id" --out "$boot"
  token=$(sed -nE 's/^.*Kernel command line: .*jnox\.challenge=([a-f0-9]{32}).*$/\1/p' "$boot/serial.log")
  digest=$(printf '%s' "$token" | sha256sum | cut -d' ' -f1)
  tr -d '\r' <"$boot/serial.log" | grep -Fx "JNOX_LINUX_INIT command=sha256sum result=$digest"
done
python3 "$tool" pair --package "$run/package-a" --first "$run/boot-a" --second "$run/boot-b"
```

공개 커밋의 Git 트리를 임시 디렉터리에 풀고, 같은 APK 두 개로 패키지를 두 번 만들었다. 커널·initramfs 등 다섯 파일이 바이트 단위로 일치했다. 각 패키지로 QEMU를 한 번씩 직접 부팅했다. 두 번 모두 Linux가 `/init`을 시작했고 PID 1이 보고한 아키텍처는 `aarch64`, 커널 버전은 `6.18.65-0-virt`였다. 호스트에서 시리얼의 커널 명령줄에 적힌 32자리 챌린지를 줄바꿈 없이 다시 해싱해 게스트 출력과 대조했다. 두 결과가 각각 일치했고 챌린지를 서로 바꾸면 두 번 모두 거부됐다. 각 게스트가 전원 종료를 요청한 뒤 커널 종료 메시지와 QEMU 종료 코드 0을 확인했다.

The machine used direct QEMU TCG with virtualization disabled. JNOX EL2 hosting with the same payloads remains open under #501. 이번 검증 범위는 QEMU 직접 부팅이며, 동일한 커널과 initramfs를 JNOX EL2에서 실행하는 시험은 #501에 남아 있다. [Hosting issue](https://github.com/Romanof123/JNOX/issues/501)
