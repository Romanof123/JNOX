# Boot the J-NOX kernel with its Rust secure monitor and TEE

The public AArch64 virtual bench implements one register-only VERSION service. An ordinary J-NOX kernel makes one call at boot. A diagnostic build uses the same call instruction to exercise both rejection paths and to call the service again. One Cortex-A72 runs in QEMU 6.2 with TrustZone emulation. The non-secure kernel runs at EL1, J-NOX Secure Monitor at EL3 and J-NOX TEE at secure EL1. The credentials, storage and real-time behavior of a deployed product are outside this result. [Acceptance criteria](acceptance.md) · [Integration issue #509](https://github.com/Romanof123/JNOX/issues/509)

일반 커널은 부팅 중 한 번 ABI 버전을 조회합니다. 진단 커널은 같은 호출 명령으로 정상 요청, 미등록 번호, 잘못된 예약 인자, 정상 재호출을 실행합니다. 가상 CPU 한 개에서 원래 호출자에게 돌아오는지 외부 디버거로 관측했습니다. 보안 저장, 키 관리, 실보드 시간 보장 및 제품 기능안전 승인은 후속 범위입니다.

## Reproduce / 재현

Start in the J-NOX checkout containing this guide. Use Linux or WSL with Git, Python 3.10+, Rust/Cargo 1.95.0 with the `aarch64-unknown-none` target, `qemu-system-aarch64` 6.2 and GNU AArch64 binutils. The two standalone firmware source trees are published together at the following fixed staging revision. The build reads each crate independently. / 이 문서가 포함된 J-NOX 체크아웃에서 실행합니다. 두 펌웨어는 고정된 공개 소스에서 개별적으로 빌드합니다. [Firmware sources](https://github.com/Romanof123/JNOX/tree/3938e56f04ef5e7853e0a413cd27e04820659e4e/firmware)

```sh
set -eu
root=$(pwd)
work=$(mktemp -d)
git fetch --depth=1 origin 3938e56f04ef5e7853e0a413cd27e04820659e4e
git archive 3938e56f04ef5e7853e0a413cd27e04820659e4e firmware | tar -x -C "$work"
cd "$root/verification/tee-smc"
python3 build_images.py --kernel "$root" --monitor "$work/firmware/JNOX-Secure-Monitor" \
  --tee "$work/firmware/JNOX-TEE" --out "$work/images"
for mode in ordinary diagnostic; do
  python3 observe.py --mode "$mode" --kernel "$work/images/$mode.elf" \
    --monitor "$work/images/monitor.elf" --tee "$work/images/tee.elf" \
    --bios "$work/images/combined.bin" --out "$work/$mode"
done
python3 observe.py --mode default --kernel "$work/images/default.elf" --out "$work/default"
python3 check_handoff.py "$work/images" "$work/handoff"
```

The loader trusts the files supplied by the operator. The image set fixes the EL3 reset PC at 0, the TEE entry at 0x20000 and J-NOX at 0x40200000. The monitor checks for a present kernel and payload with the expected completion instruction. Product image authentication is a separate requirement. / 시험 운영자가 지정한 이미지를 신뢰합니다. 누락 판정은 제품의 이미지 인증을 대신하지 않습니다.

## Results / 시험 결과

| Kernel call | Public result in x0–x3 | Observed S-EL1 entries |
| --- | --- | --- |
| VERSION | `(0,1,0,0)` | 1 |
| Unknown OEM function in the bench namespace | `(-1,0,0,0)` | 0 |
| VERSION with reserved x1 = 1 | `(-2,0,0,0)` | 1 |
| VERSION again | `(0,1,0,0)` | 1 |

The debugger followed the kernel's SMC at 0x4020009c and its continuation at 0x402000a0. During all four diagnostic calls it set and read back 57 register values in the caller, then verified their restoration. On each of the three entries into the secure payload, those 57 registers were zero. The default kernel reached its usual READY and its ELF matched the pre-change default build byte for byte (SHA-256 `f57dfeb13d35a12f52a299192a3603a64078d5c5a76031eb4f6e56b87588e44a`). [Ordinary](runs/ordinary-02/result.json) · [Diagnostic](runs/diagnostic-03/result.json) · [Default](runs/default-02/result.json) · [Image hashes](images.sha256.json)

외부 관측자는 정상·오류·재호출마다 원래 복귀 주소와 레지스터를 확인했습니다. 진단 첫 실행에서는 디버거가 FP 제어·상태 레지스터의 읽기 전용 별칭을 선택해서 첫 보안 호출 전에 시험을 중단했습니다. 쓰기 가능한 디버거 레지스터를 선택한 뒤 같은 이미지로 재실행했습니다. [First diagnostic record / 최초 진단 기록](runs/diagnostic-01/result.json) · [CPU observations / 원시 관측](runs/diagnostic-03/events.jsonl)

With the TEE missing and, separately, with the kernel missing, the first watched branch went to the EL3 handoff rejection at 0x214. Both executions reached the EL3 fault handler at 0x1e00 before entering a lower world. The complete final source set reproduced all six recorded image hashes in a fresh output directory. The first development build had failed in LLVM assembly expansion of the SIMD clearing macro. The final source uses a scalar register clear for each vector, checked at the secure entry. / TEE 또는 커널 이미지가 빠진 두 시험 모두 하위 실행 영역에 진입하기 전에 EL3 고장 처리기로 이동했습니다. 어셈블러 매크로를 수정한 최종 소스를 새 디렉터리에 빌드해 모든 이미지 해시를 재현했습니다. [Missing-image observations](runs/handoff-01/result.json) · [Observer and first attempts](observer-guide.md)

Release review promoted the secure-entry zero readings to an enforced diagnostic assertion. A fourth diagnostic run used the rebuilt images and passed that assertion on all three secure entries. / 출시 검토 의견을 반영해 보안 진입 시 검사 대상 레지스터가 하나라도 0이 아니면 진단 시험을 실패 처리합니다. 다시 빌드한 이미지의 보안 진입 세 번 모두 이 조건을 통과했습니다. [Final regression run / 최종 회귀 시험](runs/diagnostic-04/result.json)
