# Independent Alpine Linux EL1 entry / Alpine Linux EL1 독립 진입 검증

On 2026-11-30 a separate observer rebuilt JNOX and single-stepped its EL2 `eret` into the first instruction of the stock Alpine 6.18.65-0-virt Image. The guest ran `primary_entry`, enabled its EL1 MMU and used the Linux PL011 early console. The observer stopped the trial after the kernel version line. PID 1, virtual timer delivery, the regular console driver and guest poweroff remain open for #501. [Measured host source](https://github.com/Romanof123/JNOX/commit/b8d8c85aaf91495295aed82fd579e00c7850b190) · [Normalized first-run receipt](receipt.json)

| Observation | First run |
| --- | --- |
| JNOX to Linux | The EL2 instruction was `eret`. One step reached PC `0x40200000`, PSTATE `0x3c5` (EL1h, DAIF masked), `SCTLR_EL1.M=0`, `x0=0x47e00000`, `x1=x2=x3=0`. The entry’s first 64 bytes matched the raw arm64 Image. A hardware breakpoint then reached Alpine's non-EFI `primary_entry` at `0x417760a0`. |
| Live guest memory | `HCR_EL2.VM=1`. The physical stage-2 root and its single level-2 table contained 128 valid 2 MiB blocks. These mapped guest `[0x40000000,0x50000000)` to host `[0x50000000,0x60000000)`. All other slots were invalid. The observer checked the full 36,306,944-byte Image and 1,118,156-byte initramfs against the #502 hashes. |
| Guest FDT | The 1,521-byte FDT at the guest's `x0` matched the firmware operand. It described one Cortex-A72, 256 MiB guest RAM, GICv2, timer, PSCI over HVC, a 24 MHz clock and PL011. Its chosen node held the guest initramfs bounds, early console and fresh challenge. |
| Linux console origin | The observer read the source register of each trapped EL1 PL011 data write. The resulting 256 bytes contained both the physical-CPU line and the Linux version line. Both appeared on the physical serial backend with the host's `GUEST` prefix. The guest writer was `pl011_putc+0x84`, PC `0xffff8000808d71f4`, instruction `str w1, [x3]`, with `SCTLR_EL1.M=1`. All 144 bytes of that function matched the pinned Image and the function address from the original Alpine APK's `System.map`. |

독립 검증자가 JNOX를 새로 빌드하고 EL2의 `eret`를 한 명령 실행하자, CPU가 Alpine Image의 첫 명령에서 EL1h로 정지했다. 진입 시점에 실제 2단계 페이지 테이블을 읽고 전체 커널과 initramfs 해시를 #502 원본과 대조했다. `x0`가 가리키는 DTB에서도 게스트 RAM·장치·initramfs 범위를 확인했다. Linux가 EL1 MMU를 켠 뒤 PL011에 쓴 256바이트를 예외 시점의 게스트 레지스터에서 복원했다. 여기서 얻은 두 줄이 호스트 시리얼 기록과 일치했다. 이 관측은 커널 버전 줄에서 끝났다. PID 1, 가상 타이머 전달, 일반 콘솔 드라이버와 게스트 종료는 후속 검증 대상이다. [수치와 측정 기록](receipt.json)

## Reproduce / 재현

Use a Linux or WSL machine with QEMU AArch64 system emulation, `llvm-nm`, `dtc`, `fdtget`, Python 3.8+ and the Rust target `aarch64-unknown-none-softfloat`. The verifier uses only Python's standard library. Run on the designated single QEMU/build lane. Keep the host, APKs, physical dumps and raw transcripts in a fresh private output directory. [Direct fixture and input acquisition](https://github.com/Romanof123/JNOX/blob/96021d78d39abfe55170eca5ca4891d9213ee318/verification/linux-guest/README.md) · [Independent observer](witness.py)

From a checkout containing this evidence, set `INTAKE` to the directory with the two pinned Alpine APKs. `FIXTURE` is the #502 `verification/linux-guest` directory at public revision `96021d78d39abfe55170eca5ca4891d9213ee318`. The local repository must contain the measured public host commit below. The verifier stops QEMU itself after observing the version line. Allow at least 200 MiB of temporary disk space in addition to the toolchain and APKs.

```sh
set -eu
host_rev=b8d8c85aaf91495295aed82fd579e00c7850b190
target=aarch64-unknown-none-softfloat
observer="$PWD/verification/linux-host-entry/evidence/independent/witness.py"
trial=$(mktemp -d)
mkdir "$trial/src"
test "$(git rev-parse "$host_rev^{tree}")" = 2782f58bceffe0043d035dfaf87869fcfbe36ad4
git archive "$host_rev" hypervisor verification/linux-host-entry/guest.dts.in | tar -xf - -C "$trial/src"
export CARGO_TARGET_DIR="$trial/build"
cargo build --offline --locked --manifest-path "$trial/src/hypervisor/Cargo.toml" \
    --release --target "$target" --features linux-guest -j1
python3 "$FIXTURE/baseline.py" prepare --intake "$INTAKE" --out "$trial/package"
challenge=$(python3 -c 'import secrets; print(secrets.token_hex(16))')
initrd_end=$(python3 -c 'from pathlib import Path; import sys; print(hex(0x48000000 + Path(sys.argv[1]).stat().st_size))' "$trial/package/initramfs.cpio")
sed -e "s/@CHALLENGE@/$challenge/g" -e "s/@INITRD_END@/$initrd_end/g" \
    "$trial/src/verification/linux-host-entry/guest.dts.in" > "$trial/guest.dts"
dtc -I dts -O dtb -o "$trial/guest.dtb" "$trial/guest.dts"
python3 "$observer" --host "$trial/build/$target/release/jnox-hypervisor" \
    --image "$trial/package/Image" --cpio "$trial/package/initramfs.cpio" \
    --dtb "$trial/guest.dtb" --apk "$INTAKE/linux-virt-6.18.65-r0.apk" \
    --challenge "$challenge" --out "$trial/observed"
```

`entry.json` records the true Image-entry registers. `stage2.json`, the two table dumps, `live.dtb`, `live-Image.bin` and `live-initrd.bin` identify the guest's memory at that instant. `primary-entry.json` and `pl011-instruction.json` capture two later Linux instruction addresses. `trapped-uart.jsonl` contains the exception state and guest source value for each character, while `uart.log` comes from the serial backend. Each new challenge changes the effective FDT hash. A clean shutdown of the Linux guest requires a separate run that continues beyond this observer's endpoint.

Linux 또는 WSL에서 원본 APK 경로를 `INTAKE`, #502의 패키지 준비 도구 경로를 `FIXTURE`로 지정한 뒤 위 명령을 실행한다. `trapped-uart.jsonl`의 `value`를 순서대로 바이트로 읽으면 `guest-uart.bin`이 된다. 복원된 Linux 버전 문자열은 `uart.log`에서도 확인할 수 있다. `entry.json`과 메모리 덤프는 게스트 진입 시점의 기록이고 `pl011-instruction.json`은 Linux가 시리얼 데이터를 쓰는 시점의 기록이다.
