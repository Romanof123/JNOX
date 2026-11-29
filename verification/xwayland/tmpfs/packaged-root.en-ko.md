# Packaged files in the native namespace / 네이티브 이름 공간의 패키지 파일

CAP-007 · CHG-077 · REQ-010/011/014 · VER-010/011/014. [Stage 1 / 1단계](https://github.com/Romanof123/JNOX/issues/459)

[First failure and corrected guest measurements / 최초 실패와 수정 게스트 실측](evidence/packaged-root-01/README.en-ko.md)

| Existing public behavior | Selected change and failure response |
| --- | --- |
| The shell bootstrap reads an eight-entry JNOXROM1 image by basename in its own FD range. [Shell evidence](../../../docs/evidence/native-pipe-ipc-release.en-ko.md) | An opt-in broker serves the same image format at absolute root paths through the ordinary C and Rust file APIs. A package producer owns the image. An application cannot register mounts. |
| The EL0 broker owns a read-only root directory containing the volatile mount. Four 1,024-byte RAM files share twelve directory entries. Eight FDs per client, 63 path bytes, 31 per component, and 64 bytes per transfer are enforced. [Mount contract](README.en-ko.md) | Immutable entries occupy a separate flat table of up to eight ASCII basenames and 7,792 payload bytes. The name `tmp` belongs to the RAM mount. Images with a collision, invalid name, duplicate, invalid extent, or noncanonical padding fail at build time. |
| C and Rust previously read and wrote RAM files. The two-boot C gate checked loss of a named RAM marker. [Public receipts](../public-interface-runs.en-ko.md) | One C writer reads an externally supplied packaged file, then writes the observed bytes under `/tmp`. A Rust reader independently opens both names. An ungranted role checks access denial. The host compares guest-emitted bytes with the supplied fixture. |
| Package grants and IPC sender identity authorize each request. The native SDK keeps independent open positions and shares offsets across duplicate FDs. | The same grants, FD limits and open descriptions apply to both backends. Image files are system-owned, mode 0444. RW-granted clients receive EROFS for mutation and EXDEV for a cross-mount rename or hard link. A read-only or absent grant retains its existing access check. |

JNOXROM1은 기존 셸 부트스트랩에서 파일 이름으로만 읽을 수 있었다. 이 구성은 같은 형식의 이미지를 일반 C·Rust API에서 절대 경로로 읽게 한다. 이미지 파일은 최대 8개, 총 데이터는 7,792바이트이며 패키지가 선택한다. 이미지의 `tmp` 이름은 빌드 시 거부한다. RAM 파일 4개의 용량과 슬롯별 FD 8개는 유지한다. 이미지 변경은 EROFS, 마운트 간 이름 변경과 하드 링크는 EXDEV, 미허가 슬롯의 접근은 EACCES로 보고한다. C 앱이 이미지에서 직접 읽은 바이트를 RAM에 쓰고 Rust 앱이 두 경로를 다시 연다. 호스트가 게스트에서 받은 바이트 전부를 원래 입력과 대조한다. 동일 커널 재부팅에 따른 RAM 파일 소실은 기존 시험에서 다룬다.

## Package and guest / 패키지와 게스트

The `packaged-root` broker feature takes an absolute `JNOX_NAMESPACE_ROM` path at build time. The build snapshots validated bytes into its read-only ELF segment. Selecting this broker makes every image entry readable by each routed slot with `--tmpfs SLOT:ro` or `rw`. The same package authority covers both mounts. A route alone grants neither mount. A write on an already-open read-only FD reports EBADF. An exclusive create of an existing name reports EEXIST. The single component parser handles both backends and rejects dot segments. Stat reports the image file's immutable boot timestamps when boot UTC is supplied.

The C overlay's `install.py --packaged-root` selects EXDEV translation, logical 512-byte block counts for image files and O_NOFOLLOW on both backends. Image inodes occupy 3 through 2 plus the file count. New RAM inodes start above that range. The only supported image inode type is a flat regular file. Directory inodes remain limited to the six-slot live tree, including mount and reserved directories. The canonical basename validator excludes slashes, dot traversal and repeated names.

Opt-in stat and fstat request mount identity for the resolved object. The image root directory and its regular files report synthetic device 2. The RAM mount directory and its descendants report device 1. The query bit keeps the 48-byte metadata response and legacy ownership flag available to earlier callers. 이미지 루트와 그 파일은 장치 2, `/tmp`와 그 하위 항목은 장치 1이다. 경로 조회와 열린 FD 조회는 동일한 장치·inode 쌍을 반환한다.

Run in a fresh checkout with Clang/LLD, the native Rust target, QEMU AArch64, the existing Picolibc graphics runtime and a fresh absolute output path. The default independent host fixture is 143 bytes including NUL. Supply an optional third argument to replace it with your own 65–1,024 byte file. The ROM backend also accepts empty files and larger files through the format limit.

```sh
flock "$JNOX_LAB_ROOT/run.lock" sh verification/xwayland/tmpfs/packaged-root.sh \
    "$JNOX_GRAPHICS_RUNTIME" "$NEW_OUT"
```

Slot 0 is the C writer (91), slot 1 the Rust read-only reader (90), slot 2 the routed Rust client without a grant (90), and slot 3 the broker (0). Only the Rust reader receives a console grant. The runner saves the image manifest, source payload, raw UART, reconstructed readback and executable hashes. It writes `tmpfs-result.json` after byte-for-byte host comparison and all four exits. Existing shell launch, relative lookup, directory enumeration, independent per-mount grants, authenticated boot, block persistence and recovery have separate requirements. [REQ-010/011/014 and their design links](../../../docs/requirements.en.md)

`packaged-root`를 선택한 패키지의 읽기·쓰기 권한은 루트와 RAM에 함께 적용되고, 이미지 자체는 읽기 전용이다. 패키지 제작자가 이 권한의 모든 슬롯에 공개할 데이터만 선택한다. 위 명령은 4개 슬롯의 종료값 91/90/90/0과 호스트 원본 전체를 검사한다. 별도 입력을 지정하려면 명령 끝에 파일 경로를 추가한다. 경로별 권한 분리, 부팅 이미지 인증과 블록 저장 장치는 각각 후속 검증 대상이다. [한국어 요구사항](../../../docs/requirements.md)
