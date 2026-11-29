# Independent four-file directory acceptance / 4개 파일 안전 볼륨 독립 검증

**PASS on AArch64 QEMU virt.** The reviewer built a clean detached checkout of `5dddd20b412c189ec342cbb52d9ad7766da43255`, selected fresh binary inputs, and ran 11 host core tests and 29 serial guest boots on QEMU 6.2.0. All passed. The guest ran a separate Rust EL0 file client and block-owning service on a single emulated Cortex-A72, using FIFO scheduling and virtio-blk. Each cold read used a new VM on the same disposable backing file as the preceding writer. The public receipts give per-case outcomes, readback digests, disk and UART fingerprints, and QMP write and flush counts. [Acceptance #486](https://github.com/Romanof123/JNOX/issues/486) · [Format and SDK](../../../../docs/safety-volume-directory.en-ko.md) · [Receipts](receipts.json)

**AArch64 QEMU virt에서 통과했다.** 검증자가 지정 소스를 별도 체크아웃해 직접 빌드한 뒤 호스트 모델 시험 11개와 직렬 게스트 부팅 29회를 실행했다. 4개 파일 중 첫 슬롯의 calibration에는 257바이트, 마지막 슬롯의 config에는 3바이트를 넣었다. 교체 데이터 512바이트는 0부터 255까지 증가했다가 다시 0까지 감소하는 바이트열이다. 쓰기 경로와 인접 경로를 바꿔 가며 같은 디스크를 새 VM에서 읽었다.

| Guest condition / 게스트 조건 | Observed guest and media result / 앱 및 디스크 관측 |
| --- | --- |
| Acknowledged config or calibration update / 정상 교체 | Each independent writer reported ACK 2. QMP counted three sector writes (1,536 bytes) and three completed flushes. Cold reads returned all 512 replacement bytes at generation 2. The other path retained its exact 257 or 3 initial bytes at generation 1. |
| SIGKILL after commit A flush / A 플러시 직후 강제 종료 | The instrumented service reached its second completed flush with two writes (1,024 bytes). No ACK appeared. The new cold config read returned generation 2 and all 512 bytes. Calibration returned generation 1 and its original 257 bytes. Replacing config returned EROFS (−30) with zero writes or flushes. |
| Constructed torn A or B / 사본 한쪽 손상 | With A or B torn individually, a cold reader returned the surviving generation 2 and all 512 bytes. Both write attempts returned EROFS. In a separate fixture with only old B valid, the reader returned the original three bytes at generation 1 and the writer returned EROFS. |
| Conflicting or unusable copies / 모순 또는 양쪽 사본 손상 | B ahead of A, A five versus B two, two valid generation-2 records disagreeing on size/data CRC, and two invalid records each returned EBADMSG (−74). A separate active-bank bit flip with an intact old bank also returned EBADMSG. The error client verified all 512 sentinel bytes were preserved. Each trial recorded zero writes and flushes. |
| Healthy neighbor of degraded config / 열화된 파일의 정상 이웃 | A calibration writer on the persisted A-ahead-of-B config image received ACK 2, three writes and three flushes. Both cold paths returned their complete generation-2 bytes, and the config extent remained byte-for-byte identical to the cut image. |
| Read-only rights and v1 / 권한 및 v1 회귀 | A reader-only replacement returned EACCES (−13) with zero mutations. Every guest's direct block capacity call returned EACCES. The v1 guest read the original three bytes, wrote and acknowledged generation 2 after two writes and two flushes, and cold-read all 512 published bytes. |

전체 이미지 24,064바이트를 매 부팅 뒤 예상 이미지와 비교했다. 두 정상 쓰기에서 config는 LBA 13·14·16, calibration은 LBA 1·2·4만 바뀌었다. A 플러시 직후 강제 종료에서는 LBA 13·16만 바뀌었다. 사본 한쪽이 손상되거나 A만 한 세대 앞서면 해당 파일의 교체는 −30이었다. 다른 정상 파일은 계속 교체할 수 있었다. 사본 순서·세대·내용이 모순되거나 선택된 데이터가 손상되면 −74를 반환했고 사용자 버퍼는 보존됐다. v1의 두 쓰기·두 플러시와 콜드 읽기도 확인했다.

The reviewer decoded 4,876 contiguous bytes from 14 raw UART reads, checked each against the original fixture independently of the runner's parsed records, and compared every final v2 disk against its provisioned image by sector. The directory, spare and fixture-id slots remained unchanged. All 30 guard sectors (LBA 17–46, 15,360 bytes) matched the independently regenerated backing bytes with SHA-256 `d2e9523a299cb83b3eabbf28fc7df2f2d7fdfdbbfc9d24ccf93bb903501f141e`. The 512-byte successor hash was `1c7454fdb5783a77693d566de1ea54b3f3ba558f48aae8f782c199c84e355143`.

All 29 VM processes terminated by controlled SIGKILL. The raw UART contained 28 client completion markers (`SAFE COMPLETE 120`) and one pre-ACK barrier marker. The resident broker did not produce a kernel process-exit record during capture. Damaged headers, generation conflicts and corrupted payloads were constructed in disposable files. These measurements cover emulator restart and file isolation. Physical power cuts, controller cache persistence, coordinated rollback, hardware latency and product-level safety acceptance remain outside this trial.

UART 원본에서 콜드 읽기 14회의 4,876바이트를 직접 복원해 입력과 대조했다. 실행기는 모든 VM을 SIGKILL로 종료했다. 게스트 앱의 완료 표식은 28개였고 나머지 한 번은 ACK 전 플러시 표식에서 종료했다. 캡처된 커널 프로세스 종료 기록은 0개였다. 손상 섹터는 별도 시험 디스크에 구성했다. 실물 전원 차단, 장치 캐시 내구성, 일괄 롤백, 하드웨어 지연 및 제품 안전 승인은 이 측정의 범위를 벗어난다.

## Reproduction / 재현

For reproduction, check out GitHub commit `1dc6be752b9813b92a5296ca14d5fa29ab4cd742` in a separate checkout. Its Git tree `8bdcd5472d39f4e46c8a31775bfedcf386d2b06f` matches the locally measured commit `5dddd20b412c189ec342cbb52d9ad7766da43255`. 공개 커밋과 독립 검증에 사용한 로컬 커밋의 전체 소스 트리가 동일하다. [Public reproduction source / 공개 재현 소스](https://github.com/Romanof123/JNOX/commit/1dc6be752b9813b92a5296ca14d5fa29ab4cd742)

Keep this evidence directory in its own location and set `evidence` to its absolute path. Run from the separate source checkout on Linux with the documented native AArch64 toolchain and QEMU. Under the same lab lock, the standard script runs 21 boots and the independent script adds eight constructed and neighbor-remount boots. 아래 명령은 세 입력을 직접 생성하며 추가 시험도 같은 잠금을 사용한다.

```sh
git checkout --detach 1dc6be752b9813b92a5296ca14d5fa29ab4cd742
work=$(mktemp -d)
python3 - "$work" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
(root / "initial.bin").write_bytes(bytes([0, 81, 255]))
(root / "calibration.bin").write_bytes(bytes(range(253, -1, -1)) + bytes([0, 254, 0]))
(root / "successor.bin").write_bytes(bytes(range(256)) + bytes(reversed(range(256))))
PY
(
  flock -x 9
  rustc --edition=2021 --test services/safety-volume-core/src/lib.rs -o "$work/model" &&
  "$work/model" --test-threads=1 &&
  python3 verification/native-safety-volume/verify_directory.py "$work/out" \
    --count 4 --sectors 47 --seed 373748612d69763438362d6b3031 \
    --initial "$work/initial.bin" --calibration "$work/calibration.bin" \
    --replacement "$work/successor.bin" &&
  python3 "$evidence/additional_guests.py" "$work/out"
) 9>"$JNOX_LAB_ROOT/run.lock"
```
