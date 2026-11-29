# Independent acceptance of the named configuration file / 구성 파일 독립 검증

**PASS on AArch64 QEMU virt, 29 November 2026.** A clean detached checkout of `5b2646a5760fe02197c2c314c268eca5ab2cd81b` built separate native EL0 client and broker images. The independent reviewer chose an empty original, a 512-byte binary successor, and a new private 41-sector backing pattern. QEMU 6.2.0 booted 15 separate VMs under the shared serial lock. The serialized core model passed its six tests. The bilingual layout and recovery contract was committed first at `703b3e2`. [Issue #483](https://github.com/Romanof123/JNOX/issues/483) · [Contract and SDK example](../../../../docs/safety-volume-reference.en-ko.md) · [Measured guest records and QMP counters](receipts.json)

**2026년 11월 29일 AArch64 QEMU virt 기준 통과.** 빈 파일을 512바이트 이진 파일로 교체했다. 별도 체크아웃에서 다시 빌드하고 새 VM 15개에서 두 EL0 실행 이미지의 식별값, 앱의 읽기 결과와 원시 디스크를 확인했다. 호스트 모델 시험 6개도 별도로 통과했다.

| Guest condition / 게스트 조건 | Native client observation / 앱 관측 | Device and cold reader / 장치와 재시작 결과 |
| --- | --- | --- |
| Normal replacement in both directions / 양쪽 뱅크 교체 | ACK 2 and ACK 3 in separate trials | Each writer completed two sector writes and two flushes. After SIGKILL, each new reader on the same backing inode returned all 512 expected bytes at the acknowledged generation. |
| Stop after data flush / 데이터 플러시 후 중단 | The instrumented broker stopped before commit submission. The client had no ACK. | One write and one completed flush. Cold read returned generation 1 and zero bytes. The inactive bank already contained the entire replacement. |
| First flush fails / 첫 플러시 실패 | Replace and the following read on the same broker returned EIO (`-5`). | One write, zero successful flushes, one failed flush. Cold read returned generation 1 and zero bytes. |
| Final flush fails / 마지막 플러시 실패 | Replace and the following read on the same broker returned EIO (`-5`). | Two writes, one successful flush, one failed flush. Cold read returned generation 2 and 512 exact bytes. The writer received no ACK. |
| Missing path, reader mutation, unsupported flush / 경로·권한·플러시 제약 | ENOENT (`-2`), EACCES (`-13`), EOPNOTSUPP (`-95`). All 15 clients received EACCES for raw capacity. | The reader-mutation and missing-flush trials left the complete disk unchanged with zero writes and zero flushes. |
| Constructed torn commit, damaged active bank, blank disk / 커밋·활성 뱅크 손상 및 빈 디스크 | Each guest returned EBADMSG (`-74`). The client checked all 512 sentinel buffer bytes before reporting. | Zero writes, zero flushes and byte-identical media. Both damaged images still contained the previous file in the other bank. |

The reference package fixes one kernel IPC route from slot 0 to slot 1 and grants raw block access to slot 1. The service's configured role authorizes the sole caller's replace operation. Source inspection traced inactive-bank write completion, first flush completion, commit write completion, final flush completion, then the IPC success reply. The QMP counters above measure completed operations. The intermediate guest cutoff checks which sector had changed after the first flush. Host-model tests also covered the 513-byte refusal, maximum generation, invalid padding, and ambiguous write completions. [Broker](../../../../services/safety-volume/src/main.rs) · [Volume](../../../../services/safety-volume-core/src/lib.rs) · [Model cases](../../../../services/safety-volume-core/src/tests.rs)

권한은 단일 IPC 경로와 서비스 시작 역할로 고정했다. 원시 장치 권한은 1번 서비스 슬롯만 받는다. 코드에서는 두 플러시 완료 뒤에만 IPC 성공을 반환한다. 첫 플러시 직후 실제 가상 머신을 종료했을 때 이전 커밋과 새 비활성 뱅크를 각각 확인했다. 두 종류의 플러시 실패 모두 같은 서비스에서 이어진 읽기를 거부했다. 새 VM은 첫 실패 뒤에 이전 파일을, 마지막 실패 뒤에 완전한 새 파일을 읽었다. 손상 자료 세 종류에서는 보정·자동 포맷·이전 파일 반환이 관측되지 않았다.

The reviewer independently reconstructed both publication records and data banks using the documented little-endian layout, zero padding, and CRC-32C, checked against the `123456789` vector. All 20,992 bytes matched the allowed image for each trial. The 38 guard sectors in the seeded images retained SHA-256 `51fb99d25ff9a7134cc9846d01692db2e411def199fd232f088e18262ab4087a`. A separate comparison read the raw UART, including all 16 data lines per full cold read, and verified backing identity, distinct PIDs, stop-before-reboot timestamps and device counters.

독립 계산으로 커밋·데이터·패딩·CRC를 모두 대조했다. 각 디스크의 20,992바이트가 예상 결과와 일치했다. 읽기 재시작 전후의 실제 파일 식별값과 QEMU 프로세스 종료 시각도 확인했다. 물리 전원 차단, 장치 캐시의 영속성, 제품 복구 시간과 안전 승인은 실물 및 제품별 검증 범위다. 여기서 강제 종료한 대상은 QEMU 프로세스이며 손상 섹터는 호스트에서 구성했다. [Product decisions / 제품 결정](https://github.com/Romanof123/JNOX/issues/162)

## Repeat / 재현

From the source above, with the native toolchain and QEMU installed, choose a new private working directory. The gate writes separate disk images and UART files there. The replacement's SHA-256 is `d3f4ee19edd89f2590e1d0396e4043fe5c86e6e867ac592cc8bbe95b7c3faae4`. 지정 커밋에서 아래 명령으로 동일 입력을 재현할 수 있다.

```sh
fixture=$(mktemp -d)
python3 - "$fixture" <<'PY'
import hashlib
from pathlib import Path
import sys
root = Path(sys.argv[1])
(root / "initial").write_bytes(b"")
(root / "next").write_bytes(hashlib.shake_256(b"iv483-20261129-seoul:replacement").digest(512))
PY
flock -x "$JNOX_LAB_ROOT/run.lock" python3 verification/native-safety-volume/verify.py "$fixture/out" \
    --initial "$fixture/initial" --replacement "$fixture/next" \
    --sectors 41 --seed 69763438332d32303236313132392d73656f756c
flock -x "$JNOX_LAB_ROOT/run.lock" cargo test --manifest-path services/safety-volume-core/Cargo.toml
```
