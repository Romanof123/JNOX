# Development measurements for the native directory / 자체 안전 디렉터리 개발 측정

On AArch64 QEMU 6.2.0 TCG, the first integration campaign on clean source `5dddd20b412c189ec342cbb52d9ad7766da43255` passed 21 guest boots and 11 host-model tests. Every guest client used the ordinary native Rust IPC SDK. Each received EACCES for direct block access. After every VM was killed, the host compared the entire 15,872-byte backing file against its expected image, including the neighboring file slots and 18 guard sectors. The campaign contained 18 v2 boots and three v1 regression boots. [Format and recovery](../../../../docs/safety-volume-directory.en-ko.md) · [Guest runner](../../verify_directory.py) · [Per-boot fingerprints and counters](receipts.json)

The seeded 31-sector image had three directory slots in the order `calibration`, `spare`, `config`. The initial config and calibration files held 61 and 209 bytes. The separate replacement held 303 bytes. The two positive writer cases booted on separate copies of that starting image.

| Trial | Client and disk observation |
| --- | --- |
| Replace config, then replace calibration in a separate trial | Both writers received generation 2 after three completed sector writes and three successful device flushes. In new VM processes, the changed name returned all 303 successor bytes and the adjacent named file retained its complete generation 1 contents. |
| Kill between metadata writes | The instrumented broker stopped after writing the inactive bank, flushing, writing copy A and flushing. Live QMP reported two writes and two flushes. After SIGKILL, the fresh reader returned generation 2 and all 303 bytes. Calibration stayed at generation 1. A writable service attempting another replace on the degraded config returned EROFS with zero device mutations. |
| Tear copy A or B separately after acknowledgment | Each constructed fixture combined bytes from two generations in one metadata copy. A new read returned the intact generation 2 and all 303 bytes. A replace on each degraded fixture returned EROFS. |
| Corrupt the active bank, or give B a newer generation than A | Config returned EBADMSG and the caller's sentinel buffer stayed intact. A fresh guest reading calibration from the same disk with the damaged config payload still returned its 209 original bytes. A read-only service denied replacement with EACCES. |
| Legacy format | A provisioned JNXSAFE1 config opened at generation 1. Replacing it used two writes and two flushes before returning generation 2. A new reader recovered all 303 bytes from the same disk. Six v1 and five v2 model test groups ran before the guest campaign. |

For reproduction, check out GitHub commit `1dc6be752b9813b92a5296ca14d5fa29ab4cd742` in a separate checkout and use a fresh output directory under the lab's execution lock. The public commit and the locally measured commit `5dddd20b412c189ec342cbb52d9ad7766da43255` share Git tree `8bdcd5472d39f4e46c8a31775bfedcf386d2b06f`. 아래 공개 커밋의 전체 소스 트리는 개발 측정에 사용한 로컬 커밋과 동일하다. [Public reproduction source / 공개 재현 소스](https://github.com/Romanof123/JNOX/commit/1dc6be752b9813b92a5296ca14d5fa29ab4cd742)

```sh
git checkout --detach 1dc6be752b9813b92a5296ca14d5fa29ab4cd742
flock "$JNOX_LAB_ROOT/run.lock" python3 verification/native-safety-volume/verify_directory.py "$NEW_OUT" --seed 486d9aba --count 3 --sectors 31
```

두 파일을 각각 별도의 시작 이미지에서 교체했다. 매번 장치 쓰기 3회와 플러시 3회가 끝나야 앱에 세대 2가 반환됐다. 새 VM의 정상 읽기에서 수정한 파일의 303바이트 전부와 다른 파일의 원래 세대·내용을 대조했다. 커밋 A 플러시 직후 실제 가상 머신을 강제 종료한 경우에도 새 파일을 읽었고, 복제본 상태가 불일치하는 파일의 추가 쓰기는 EROFS였다. 한쪽 메타데이터 사본이 찢어진 입력은 호스트가 구성했다. 선택된 데이터가 손상되거나 B가 A보다 앞선 비정상 상태에서는 손상 오류를 반환했다. 파일 권한 거부와 이전 v1 형식의 읽기·교체·재부팅도 통과했다.

This report covers disposable virtual disks and an abrupt QEMU process stop at a specified boundary. Physical power loss, hardware flush behavior, product latency and production safety qualification have separate acceptance criteria. 실물 매체의 전원 단절·플러시 동작, 복구 마감시간과 제품 안전 승인은 별도 검증 대상이다. [Issue #486](https://github.com/Romanof123/JNOX/issues/486)
