# Packaged root and RAM on AArch64 virt / 패키지 루트와 RAM 실측

[Independent verdict with a 1,024-byte input and post-exit slot reclamation / 1,024바이트 입력과 종료 후 슬롯 회수 독립 검증](independent.en-ko.md)

The final measured source `cd0747a2ffb33b1325f0fe89a426aa4f29a21caa` added mount identity to the earlier namespace guest. Two cold QEMU processes booted kernel SHA-256 `285fd3c90d86d21057acdb8e2e3e8e739383c83c8368ee99072b83f48337dc84`. Each returned 91/90/90/0 and the same 143-byte readback. C required matching stat/fstat device and inode on the two regular files and both mount roots. The image reported device 2 and RAM reported device 1. On each boot C exclusively created the RAM file. It was still named when the Rust reader exited at the end of the first boot. [Guest assertions](../../packaged-root.c)

최종 소스의 같은 커널을 새 QEMU 프로세스에서 두 번 부팅했다. 각 부팅에서 C의 경로 조회와 열린 FD 조회가 루트 디렉터리·패키지 파일에는 장치 2, RAM 마운트 디렉터리·복사본에는 장치 1과 동일한 inode를 반환했다. 첫 부팅에서 남긴 RAM 파일 이름을 두 번째 부팅에서도 배타적으로 새로 만들었고, 원본 143바이트를 두 번 모두 대조했다.

For CAP-007 Stage 1, one native C process copied a 143-byte file from `/sample.bin` to `/tmp/sample.bin`. A second, read-only Rust process compared both files and returned every RAM byte over its granted console. A third routed Rust process without mount rights was denied access to both paths. The host reconstructed the bytes and compared them with the original fixture. The source and readback SHA-256 were both `985f19128703afeee38d22797c0cae5f450cc290a6a5b9253dd908420e9032ff`. [Compact machine-readable observations](receipts.json) · [Reproduction and contract](../../packaged-root.en-ko.md)

| Source and run | Kernel SHA-256 | Observed result |
| --- | --- | --- |
| First namespace build `5caafd5e3210ccbda1884dbae92bbe4eef1cc73f` | `89aa93fe7d3ea19605c979f2be2dde381f05bf793487a142191c9fbf71ae34e4` | PID 0 exited 167 at the C cross-mount rename assertion. The observer stopped on this first unexpected status. |
| Corrected namespace build `da0516b269fe9dc52f4fb35ad6510d638be9cc58` | `86abd3effc344104df627bedafdac378f9164adbf56073109cd9871016a37a08` | C writer 91, Rust reader 90, ungranted Rust caller 90, broker 0. The default fixture included NUL and crossed the 64-byte service transfer limit. |
| Existing volatile four-role gate at the same corrected source | `e7bcb47f15cf2458bd2658153fc89890eb21b4b5f2354bc730d53dec485ea8ee` | Writer 88, read-only reader 88, ungranted caller 88, broker 0. |

Source inspection after the first failure found the broker's native cross-mount error 18 missing from the Picolibc errno translator, whose default is EIO. The package-specific C overlay now maps 18 to EXDEV. The corrected guest exercised link and rename in both directions, rejected image mutation, opened both backends with O_NOFOLLOW, and checked image versus RAM block counts. All boots used a single Cortex-A72 CPU on QEMU virt, GICv2 and the native FIFO profile.

Both default graphics SDK configurations rebuilt to their existing public pins. The ordinary #474 profile produced `b4a91dcb62111bc9852b54a29db4bc2c0be17eaa5c176ed7e90cc47c8bde9901`. Layering the sole SDK change from recovery #476 (`d071556438a5e774fd9b522e487ac989d4b9901f`, O_NOFOLLOW) onto the candidate SDK produced `e4cca1e65223b687464c214d46451eb8dcc7f30a581433fc3c374fb09a87b889`. This comparison built the two SDK archives. The namespace and existing four-role RAM workloads supplied the guest observations.

The final mount-identity source repeated both archive comparisons, the canonical-image check, eight malformed-image controls, and the default RAM guest. The latter booted kernel SHA-256 `2499a9ae1662a28ee9581bc5846e8315226c747750e7eddc03f0d12d94290ed3` and returned 88/88/88/0.

The #379 shell packager produced identical child names, file records and all 8,192 image bytes before and after the shared format change for the selected binary and empty entries. The actual broker build script accepted the canonical image and rejected eight inputs. These covered two invalid image lengths, the reserved `tmp` mount name, a slash in `tmp/child`, a parent component, a duplicate basename, an invalid extent offset and nonzero padding. No rejected case emitted an image snapshot.

단일 Cortex-A72 QEMU 가상 머신에서 C 앱이 패키지의 143바이트를 RAM으로 복사했다. 읽기 전용 Rust 앱이 두 경로를 따로 열어 대조하고 RAM에서 읽은 바이트 전부를 반환했다. 원본과 수신본의 SHA-256이 같았고, 마운트 권한이 없는 세 번째 앱은 두 경로 모두 거부됐다. 최초 게스트는 마운트 간 rename 검사에서 167로 종료했다. SDK의 네이티브 오류 18 변환 누락을 고친 소스는 91/90/90/0으로, 같은 소스의 기존 RAM 회귀 시험은 88/88/88/0으로 종료했다.

수정된 C 게스트는 양쪽 마운트의 O_NOFOLLOW, 링크·이름 변경의 EXDEV, 읽기 전용 이미지 변경 거부를 확인했다. #474와 #476의 기존 SDK를 각각 재구성해 공개 지문과 일치시켰다. 두 입력에 대한 기존 셸의 파일 레코드와 이미지 전 바이트가 유지됐고, 패키지 생성 시 잘못된 입력 8개를 모두 거부했다. 이번 관측 범위는 QEMU에서의 읽기 전용 루트와 휘발성 파일 접근이다. 재부팅 휘발성은 기존 두 번의 콜드 부팅 기록에서 다루며, 영속 볼륨과 실물 복구는 후속 단계에 남아 있다.
