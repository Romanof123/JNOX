# Independent DOS media acceptance / DOS 매체 독립 검증

Both formats passed five boots each on the AArch64 QEMU virt profile in the receipt. The measured local commit was `e5056f6245e4b407b100d1126a8fe5da5976c297`. The public source has the same tree `7589624b77ab68caf619ce65135ec5367f7da3cd`. [Public measured source](https://github.com/Romanof123/JNOX/commit/edacbbe0d7462f4420354622a1c39cc7b34ca56a)

Each independently populated mkfs.fat image contained a protected 163-byte root file, an empty file, and a fragmented 6,757-byte nested file. FAT12 chain entries 341 and 682 span FAT byte offsets 511–512 and 1023–1024. Neighbouring packed entries 340 and 683 also occur in the live chain. The fresh reader compared every byte and EOF. Separate malformed-image boots rejected a self-cycle and disagreement between the two FAT copies. Each read-only boot preserved the entire image and recorded zero block writes and flushes.

On each writable volume the guest denied raw access, missing-file writes, growth and the protected-file write. It then acknowledged a 43-byte overwrite at offset 509. QMP recorded two sector writes and one flush. A whole-image comparison isolated the patch to the two independently selected sector addresses in the receipt. A fresh guest recovered the full expected nested file, and mtype independently extracted all three files. fsck.fat -n returned 0. This run measured the virtual profile. Physical-device behavior, creation, allocation and resize remain outside its scope.

두 형식 각각에서 읽기 전용, 순환 체인, FAT 복사본 불일치, 권한 검사와 쓰기, 콜드 읽기까지 다섯 번 부팅했다. FAT12의 홀수·짝수 경계 항목을 실제로 통과했다. 두 형식 모두 보호된 루트 파일 쓰기를 거부했고, 허용한 43바이트 패치 외에는 전체 디스크의 모든 바이트가 보존됐다. 재부팅한 게스트와 호스트 mtype에서 파일 내용을 확인했고 fsck.fat 검사를 통과했다. 실물 장치와 파일 생성·할당·크기 변경은 이번 검증 범위 밖이다.

## Reproduction / 재현

Retain accept.py from this evidence directory. In a clean checkout of the measured public commit, with the native media build dependencies, QEMU, dosfstools and mtools on PATH, run the following with a fresh private output path. Hold the shared lab lock for the full run when using a shared host.

```sh
python3 "$verifier/accept.py" "$(git rev-parse HEAD)" "$fresh_output"
```

Fixture file and patch bytes are deterministic. mtools directory timestamps can change whole-image hashes between runs. Each run calculates its own expected whole image before comparison. The script uses the measured repository's packaging, guest protocol parser and QMP capture interfaces. Outputs include private raw images and console captures. The compact public measurements are in [receipt.json](receipt.json).

검증 스크립트를 보관한 뒤 해당 공개 커밋의 깨끗한 작업 트리에서 실행한다. mtools가 기록한 시각에 따라 전체 이미지 해시는 달라질 수 있으며, 매번 그 실행의 원본으로 예상 디스크 전체를 계산한다.
