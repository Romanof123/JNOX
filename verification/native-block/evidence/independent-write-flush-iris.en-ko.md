# Independent write and flush verification / 쓰기·플러시 독립 검증

**PASS / 통과** · Source `20d93fd10b9465b98d6bde9e9e83256fcdaae59a` · [CAP-007 #481](https://github.com/Romanof123/JNOX/issues/481)

A clean, detached checkout built the native Rust writer, reader and AArch64 kernels. Twelve host tests and nine fresh QEMU boots passed. A tenth boot measured the block backend directly. All boots used QEMU 6.2.0 TCG. Every attached test disk was a newly created private regular file. The writer and cold reader used the same trial file in two distinct VM processes.

| Measured / 실측 | Result / 결과 |
| --- | --- |
| Native write order / 쓰기 순서 | Two 512-byte writes to LBAs 74 and 148, then FLUSH. Submitted/completed counters were 1/1, 2/2, 3/3. Each used descriptor had head 0, length 1 and status 0. The guest acknowledged FLUSH and exited before the runner terminated the first VM. |
| Device / 장치 | The QEMU trace showed two single-sector writes to the selected LBAs and three successful request completions. On a separate fresh copy, QMP `query-blockstats` before guest execution and after writer exit, while QEMU was still running, measured **2 writes, 1,024 bytes, 1 flush, 0 failed flushes and 0 reads**. |
| Cold restart / 재부팅 | An independent prelaunch check found the same backing device and inode in both processes. All 76,288 bytes matched the expected postimage before starting the cold reader and after it exited. All 75,264 bytes in the other 147 sectors matched the input. The three guest UART readbacks independently matched all 512 expected bytes at LBAs 0, 74 and 148. |
| Rejections / 거부 | Write at LBA 149 returned ERANGE with submission count 0. FLUSH while a write awaited reap returned EBUSY with submission count 1. The ungranted peer and the read-granted owner received EACCES for write, flush and mutation reap. A write grant on a read-only medium returned EROFS. With FLUSH unadvertised, submit returned ENOTSUP with both ring counters 0. All three control disks matched the preimage and their QEMU traces showed zero block request completions. |
| Existing read path / 기존 읽기 경로 | Four #478 boots covered a read-only disk, absent disk (ENODEV), writable disk (EROFS) and disabled grant (both callers exited 96). All three 512-byte UART reads from the read-only disk matched the original fixture. |

**재현 입력.** 149개 섹터의 각 LBA를 `i`라고 하면 입력 섹터는 `hashlib.shake_256(f"v481-review-iris/base/{i}".encode("ascii")).digest(512)`이다. 중간(74)·마지막(148) 섹터의 새 페이로드에는 `base` 대신 `after`를 쓴다. 십진수 LBA에는 선행 0이나 줄바꿈이 없다. 아래 실행기의 독립 입력 옵션에 이미지와 두 페이로드를 지정한다. The same formula reconstructs both full images without importing the project's fixture generator. Pass the concatenated input sectors and both payload files to the [write gate](../write-flush.en-ko.md), then pass the original image to the [read-only gate](../README.en-ko.md).

| SHA-256 | Value |
| --- | --- |
| Preimage / 쓰기 전 | `636efc1e4280e639388145f56153d695c5685faab9b3fc4bef36206d42ff460e` |
| Postimage / 쓰기 후 | `81240e2f329aa165e1d03f77813c949c36fcf643a727045e4d313804ea35fbff` |
| Payload 74 | `3c994ee7799477c1485bd56e963c965273952d7fc60ef793e9d71e96ad036cb2` |
| Payload 148 | `54333ee59a22d9ee7e568c40a6620aae0542886f7cceeea4e95f4c827796b15b` |

네이티브 Rust 호출자가 두 쓰기와 FLUSH를 차례로 완료했다. QEMU 종료 전 별도 장치 계측에서도 쓰기 2회, 성공한 플러시 1회를 확인했다. 동일 파일을 새 VM이 열기 전과 종료한 뒤 전체 76,288바이트가 독립 예상값과 일치했다. 권한 거부, 범위 초과, 진행 중 중복 제출, 읽기 전용 매체와 미지원 FLUSH 처리도 확인했다.

**Scope / 범위.** The tested persistence boundary is an orderly virtual restart. Timeout, malformed completion and device-reported FLUSH failure received source review only. 시간 초과·비정상 완료·장치 FLUSH 실패는 소스 검토 범위다. 실물 매체, 비정상 전원 차단, 제품 인증은 이 판정의 범위 밖이다.
