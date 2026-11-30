# Independent startup review / CPU1 기동 독립 검증

All 12 final cold boots passed on QEMU 6.2.0, `virt-6.2`, Cortex-A72, GICv2, 128 MiB and 62.5 MHz. The main native guard was frozen from local commit `5e4d2170`. The public #517 merge `5e9e3b32` has the same Git tree `eb933263a08d82e3ba6019ebe062a3ee17389566`. The fresh-build instructions use that public base. The historical permit cohort uses `7c9a0d75`. Each overlay changes five files. The per-cohort freeze records identify the base, tree and blobs. The local freeze commits identify the build inputs in the manifests.

| Actual guest | Guard on, two CPUs | Same guarded ELF, CPU1 absent | Default one CPU |
| --- | --- | --- | --- |
| Main loan producer / reader / batch | FIFO and RR exited 73/74/17 | Both policies returned PSCI −2 and parked before app admission | FIFO/RR exited 73/74/17 |
| Historical permit sender / controller / supervisor | FIFO and RR exited 71/72/73 | Both policies returned PSCI −2 before app admission, with zero journal use and zero device | FIFO/RR exited 71/72/73 |

The guarded two-CPU FIFO profile used instruction counting. Guarded two-CPU RR used the QEMU default clock. Every single-CPU control used instruction counting. CPU1 stayed in its own masked EL1 WFE loop and CPU0 ran the application frames. At the end of every positive guarded boot the CPU1 PC and SP were independently read from its real GDB thread. Seven 64-bit fields from physical RAM agreed with CPU1 SP, affinity, EL1, clock, uncached/untranslated startup, linked stack and the nonzero CPU0 cookie. The linked sequence stores the six measurements before publishing via STLR, and CPU0 acquires the cookie with LDAR. All missing-secondary runs reached CPU0's linked park with seven zero startup words.

In a separate instrumented boot, instruction bytes and GPR results of actual MPIDR and frequency reads gave MPIDR 0x80000000/0x80000001 and 62,500,000 Hz on GDB threads 01/02. CPU0 issued HVC #0 with the PSCI CPU_ON ID 0xc4000003, affinity 1, the actual entry and the cookie. CPU1 presented that cookie to its linked STLR. QEMU 6.2's target XML omits MPIDR on this target. Actual PC, SP, PSTATE and CNTFRQ_EL0 were available in ordinary terminal debugger reads; QMP also provided the model's affinity and counter-frequency properties. The six first current-main attempts reached their UART markers and stopped during observer register enumeration. Their original raw UARTs and failed receipts are retained.

An additional two-CPU historical-permit diagnostic resumed only CPU0 after CPU_ON succeeded. The unchanged guest observed 31,250,001 elapsed counter ticks against its 31,250,000-tick threshold, printed `NATIVE SECONDARY FAIL TIMEOUT` and parked before any application marker. CPU1 was still at its entry. Independent physical reads of ACK and output both returned eight zero bytes. This is debugger-induced startup loss.

The full permit verifier checked all four successful permit boots against the actual ELF and captured RAM. In each it matched 167 protected journal rows to UART, verified the CRC of the 44-byte sequence-4 frame, observed the sequence-3 expiry and output fall, then confirmed an independent eight-byte device read of zero. The historical roles were rebuilt from unchanged source. Comparing their executable words with #514 found four different sender ADR encodings, two receiver `Receiver::accept` instantiations which exchanged link order and 194 different receiver words, and matching supervisor instructions. The manifests and UART agree on the exact executed ELF in each boot. The two timeout/affinity diagnostic experiments do not contribute timing scores for #401.

현행 일반 loan 워크로드와 과거 permit 워크로드를 각각 독립 빌드했다. 두 CPU에서 opt-in 기동 후 CPU1은 독립 EL1 스택에 대기했고, CPU0의 세 앱은 예상 코드로 종료했다. 동일 이미지에 CPU1이 없으면 PSCI −2 뒤 앱 진입 전에 정지했다. 별도 실험에서는 실제 CPU_ON 성공 뒤 CPU1 실행만 보류하여 31,250,000틱 임계값을 넘고 TIMEOUT으로 정지하는 경로까지 확인했다. permit 경로의 전체 RAM·UART 대조, 원래 출력 하강 및 최종 출력 0은 전체 검사 결과에 기록했다. 중앙 코어의 일반 역할 실행을 검증한 범위이며 CPU1의 앱 실행, 코어 간 grant 전달, 16 ns 출시 기준 및 실물 타이밍은 후속 과제다.

## Replay

The packet includes the raw UART, separate physical words, GDB/QMP receipts, build manifests, linked excerpts, initial failures and checksums. Outside the packet, the independent lab retained 80,412,864 bytes of raw RAM over the six historical-permit runs. A compact replay verifies file hashes, startup/park cross-checks, role identities, exits and direct device values. Full journal-versus-RAM validation needs the ELFs and RAM from a fresh boot. From the extracted packet on Linux, run:

```sh
sha256sum -c SHA256SUMS
python3 -B harness/review.py final --compact
```

## Fresh builds

Use QEMU 6.2, AArch64 GNU binutils, Clang/LLD and Rust 1.95.0 with `aarch64-unknown-none` and `aarch64-unknown-none-softfloat`. Set `packet` to the extracted packet, `work` to a fresh local directory, and `repo` to a local JNOX clone containing both pinned commits. Keep each source checkout and generated output under `work`. Run one guest at a time.

```sh
mkdir -p "$work"
for cohort in main permit
do
  if test "$cohort" = main; then
    base=5e9e3b322dae51addc559bb11f1cd2458709d0c2
    patch=main-guard.patch
  else
    base=7c9a0d75a9d5a55d9402f1017a762793529e4212
    patch=startup-candidate.patch
  fi
  src="$work/source-$cohort"
  git clone --no-checkout "$repo" "$src"
  git -C "$src" cat-file -e "$base^{commit}" || git -C "$src" fetch https://github.com/Romanof123/JNOX.git "$base"
  git -C "$src" checkout --detach "$base"
  git -C "$src" apply --index "$packet/$patch"
  git -C "$src" -c user.name="Local verifier" -c user.email=local@invalid.example commit -m "Freeze guard"
  revision=$(git -C "$src" rev-parse HEAD)
  python3 -B "$packet/harness/matrix.py" --work-root "$work" --source "$src" \
    --revision "$revision" --cohort "$cohort" --attempt final || exit 1
done
python3 -B "$packet/harness/review.py" "$work/final" --output "$work/full-review.json"
python3 -B "$packet/harness/live_start.py" --kernel "$work/final/main/build-fifo-guard/package/kernel.elf" --out "$work/live"
python3 -B "$packet/harness/lost_ack.py" --kernel "$work/final/permit/build-fifo-guard/package/kernel.elf" --out "$work/lost-ack"
```

For a fresh run compare trees and blobs with both freeze records. Local commit IDs can vary with commit metadata. Package manifests and each boot's receipt bind the rebuilt images to that run. The two diagnostics use debugger stops and the lost-ack case deliberately changes which core the emulator resumes.
