# Reproducing the #509 QEMU observations / #509 QEMU 관측 재현

Run on Linux or WSL with Python 3, `qemu-system-aarch64` and `aarch64-linux-gnu-nm`. In the example, the current directory contains the five ELFs and the packed ROM under `images/`. Set `observer` to the location of `observe.py` and keep `gdb_remote.py` beside it. Each command takes exclusive ownership of one guest and needs a fresh output directory.

Linux 또는 WSL에서 Python 3, QEMU AArch64, GNU AArch64 nm를 사용한다. 아래 예시는 현재 디렉터리의 `images/`에 ELF 다섯 개 및 결합 ROM이 있는 경우다. `observer`에는 `observe.py` 경로를 설정하고 같은 위치에 `gdb_remote.py`를 둔다. 실행마다 새 결과 디렉터리를 사용하며 세 부팅을 차례로 진행한다.

```sh
observer=verification/tee-smc/observe.py
for profile in ordinary diagnostic
do
  python3 -B "$observer" --mode "$profile" --kernel "images/$profile.elf" \
    --monitor images/monitor.elf --tee images/tee.elf --bios images/combined.bin \
    --out "results/$profile" || exit 1
done
python3 -B "$observer" --mode default --kernel images/default.elf --out results/default
```

The runner connects directly to QEMU's GDB remote protocol on a temporary Unix socket. It resolves ELF symbols independently, sets hardware breakpoints on transitions and fault parks, records instruction bytes and reads target-XML registers. It keeps the breakpoints active through the UART READY notification. An ordinary run leaves guest registers untouched. During diagnostic runs it seeds x8–x30, Q0–Q31, FPCR and FPSR at the SMC, checks all 57 patterns at the first resumed instruction, and restores the original caller values before continuing. The input argument registers and SP retain their original values. The default 120-second watchdog covers setup and debugger stops.

임시 Unix 소켓에서 QEMU의 GDB 프로토콜을 직접 사용한다. ELF에서 심벌 주소를 읽고 전이·결함 지점에 하드웨어 중단점을 설치하여 명령 바이트와 실제 레지스터를 기록한다. UART READY까지 중단점을 유지한다. 일반 구성은 레지스터를 관측만 한다. 진단 구성은 SMC 직전에 x8–x30, Q0–Q31, FPCR, FPSR에 표식을 넣고 첫 복귀 명령에서 57개의 표식을 모두 확인한다. 그 뒤 원래 값을 복원하고 커널 실행을 재개한다. 인자 레지스터와 SP는 원래 값을 사용한다. 기본 관측 제한은 도구 준비 및 디버거 정지를 포함해 120초다.

**Results / 결과.** A zero exit code and PASS in `result.json` indicate the profile reached its final checks. Each secure run produces `events.jsonl` (raw observations), `serial.log`, `qemu.stderr` and `result.json` (hashes, arguments and verdict). The bare control produces the serial and result files and QEMU stderr. The observer sends SIGTERM to the single guest it launched at the end of the run. / 종료 코드 0 및 `result.json`의 PASS가 해당 구성의 최종 판정이다. 두 보안 구성은 원시 레지스터 이벤트, UART, QEMU stderr, 해시·인자·판정을 보존한다. 기본 구성은 UART, stderr 및 판정을 보존한다. 각 실행 종료 시 관측기가 자신이 시작한 QEMU에 SIGTERM을 보낸다.

**Reference observation / 기준 관측.** On QEMU 6.2.0, `ordinary-02` returned version 1.0 once and `diagnostic-03` returned success, unsupported, invalid argument and success at the same kernel PC 0x402000a0. The TEE entry deltas were 1/0/1/1. At each of the three actual secure entries, all 57 sampled non-argument registers were zero. All 57 diagnostic canaries were restored on each of the four returns. `default-02` printed only BOOT and READY. The original diagnostic setup attempt `diagnostic-01` stopped before the first SMC when its FPCR/FPSR writes read back zero through duplicate system-register definitions. Selecting the FPU feature definitions (FPSR 66, FPCR 67 on this target) exercised the nonzero patterns on subsequent runs. The same image hashes were used throughout.

QEMU 6.2.0의 `ordinary-02`는 버전 1.0을 한 번 반환했다. `diagnostic-03`의 성공·미지원·예약 인자 오류·성공 네 호출은 모두 커널 PC 0x402000a0에 복귀했고 TEE 진입 횟수는 1/0/1/1이었다. 보안 영역에 진입한 세 번 모두 관측한 인자 외 레지스터 57개가 0이었고 비보안 영역에 복귀한 네 번 모두 원래 표식 57개를 확인했다. `default-02`는 BOOT와 READY만 출력했다. 진단 첫 시도 `diagnostic-01`은 중복 시스템 레지스터 정의로 FPCR/FPSR 쓰기를 읽어보니 0이어서 SMC 실행 전에 중지됐다. 같은 이미지에서 FPU 정의(FPSR 66, FPCR 67)를 사용한 뒤 비기본값을 확인했다.
