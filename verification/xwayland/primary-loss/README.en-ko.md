# Primary Xwayland departure with a live X11 client / X11 클라이언트 연결 중 주 서버 종료

This test server renders the first session normally. After Mosaic has authenticated and responded to input, the compositor can send the existing rootful Wayland close event. The diagnostic handler verifies the current lock in public PID 1 and calls the native `_exit(86)` without running Xwayland's `UnlockServer`. A failed precondition exits 87 and fails the trial. Slot 5 runs the same ELF and follows the ordinary close handler. Kernel process retirement, broker cleanup, the admission decision and the surviving client connections all use their existing implementations. The departure is deliberate. Spontaneous server crashes and physical-board recovery remain separate measurements. [Peer EOF control](../resident/rotation.en-ko.md) · [#475](https://github.com/Romanof123/JNOX/issues/475)

Mosaic가 첫 세션에서 인증과 입력 처리를 완료하면 컴포지터가 기존 Wayland 닫기 이벤트를 보낸다. 시험용 서버의 PID 1만 현재 잠금을 검사한 뒤 정상 시스템 호출로 프로세스 자체를 종료한다. 종료 정리 함수를 우회하므로 잠금 경로가 남을 수 있다. 후속 서버 PID 5는 같은 ELF를 실행한다. 커널의 프로세스 퇴장, 브로커 정리, 후속 실행 허가와 기존 연결은 실제 런타임을 사용한다. 자발적인 서버 충돌이나 실물 보드의 복구 성능은 별도 측정 대상이다.

## Building the diagnostic / 진단 서버 빌드

Start with the verified no-follow server directory and its original dependency paths on Linux. Use a fresh output directory outside that build and its parent. The builder takes the shared lock. It copies the source and object trees and replays the original final link in the copy. That replay must reproduce SHA-256 `6e1b881d7682b2e8e0af9b7ef76e24794fc0022392b129dc85dd96571fa77d91` byte for byte. It also verifies the pinned upstream tarball, both input source files and the exact `libjnox-wayland-os.a` named by the linker. The selected OS archive is `e4cca1e65223b687464c214d46451eb8dcc7f30a581433fc3c374fb09a87b889`. Its tmpfs adapter supports the upstream lock reader's `O_NOFOLLOW`. [Measured lock controls](../lock-owner/README.en-ko.md)

```sh
base="$JNOX_LAB_ROOT/448-full-native-nofollow-01/run/server"
python3 verification/xwayland/primary-loss/build.py "$base" "$TRIAL_SERVER" \
  "$JNOX_INPUT_ROOT/xwayland-24.1.6.tar.xz" "$JNOX_LAB_ROOT/run.lock"
```

The diagnostic build patches two private source files, recompiles them using their original compiler commands, recreates the private OS convenience archive and repeats the static link. `primary-loss.json` records the source, patch, header, object, archive, link and load-image identities plus the recorded commands. `Xwayland.sha256` binds that output to its unstripped ELF. Debug stripping for packaging must preserve the ELF entry point, ABI note, three load segments and the witness address. A canonical input mismatch stops the build before a diagnostic receipt is issued. [Builder](build.py) · [Receipt validation](../resident/primary_loss_receipt.py)

기존 no-follow 빌드의 소스·오브젝트를 새 디렉터리에 복사한다. 먼저 수정 전 링크 결과가 원본 SHA-256과 바이트 단위로 일치하는지 검사한다. 이어서 복사본의 C 파일 두 개만 다시 컴파일하고 정적 링크한다. 시험용 영수증에는 원본과 수정본 소스, 오브젝트, 선택한 OS 아카이브, 최종 ELF, 로드 영역 및 명령을 기록한다.

## Lock observations / 잠금 관찰

The observer reads exactly eight 64-bit words at the named ELF symbol in each role's private memory. Both start at zero. Stage is the final word written. [Witness](fixture.h) · [Upstream call sites](fixture.patch)

| Point / 시점 | Required observations / 합격 조건 |
| --- | --- |
| Focused close in PID 1 | `[1, 1, old_inode, 1, 0, 0, 0, 1]`. The real permanent name opens read-only with no-follow and contains precisely nine spaces, digit 1 and newline followed by EOF. It is a regular mode-0444 file with one link and 11 bytes. The temporary name is absent. |
| Reacquisition by PID 5 | `[1, 5, old_inode, 1, ESRCH, new_inode, 5, 3]`. The actual `LockServer` collision branch reads that same inode through its existing descriptor, parses PID 1, calls `kill(1, 0)`, receives `ESRCH` and successfully unlinks the old name. Its successful link and temporary-name cleanup precede a read-only check of the new PID 5 record and distinct inode with the same size, mode and link count. |

The observer must also require the first session's real EOF, PID 1 status 86, authenticated second session, blue redraw from new input, Tiles continuity and all six terminal statuses. Marker-only results cannot satisfy the combined trial. Source submission precedes serial build and guest acceptance.

관찰자는 각 서버의 독립 메모리에서 지정된 64바이트만 읽는다. 이전 inode가 실제 PID 1의 잠금이었는지, PID 5의 원본 충돌 처리 분기에서 같은 inode와 PID, `ESRCH`, unlink 성공을 관측했는지 대조한다. 새 inode의 PID 5 기록과 임시 경로 부재를 검사하고, 이어 Mosaic의 EOF·재인증·화면·입력과 Tiles의 지속 동작을 함께 확인한다.

## Measured recovery / 실측 복구 결과

Two cold boots at `aef9fef` used the same diagnostic runtime SHA-256 `36648e34c171e6fd8ace6e2d7e0eae47f939827fc917da55689ee744a218874c` in both server slots. The canonical ELF was reproduced byte-for-byte before the diagnostic edits. The ordinary and diagnostic package selectors each accepted their own server and rejected the other. [Profile selection test](check-profiles.py) · [Build and guest identities, lock records and frame digests](measured.en-ko.json)

| Cold boot / 부팅 | Primary exit / 주 서버 종료 | Lock observed by successor / 후속 잠금 관찰 | First stable successor frame after retirement / 종료 관측 후 첫 안정 화면 |
| --- | ---: | --- | ---: |
| Diagnostic 1 | 86 | inode 4, PID 1 gone; acquired inode 5 for PID 5 | 5.609 s |
| Diagnostic 2 | 86 | inode 4, PID 1 gone; acquired inode 5 for PID 5 | 5.547 s |
| Ordinary server with focused close | 0 | Ordinary cleanup and renewed connection | 5.543 s |

In each run Mosaic PID 4 received EOF while connected and authenticated to the successor. The four real captures per run, each with 38,400 matching pixels, matched the hashes of the earlier [server-first screenshots](../resident/rotation.en-ko.md). Tiles processed a key in each generation and advanced its frame callback count from one to three. The intervals include host polling and frame stabilization. The normal-control kernel and the diagnostic kernel have distinct hashes.

두 진단 부팅에서 PID 1이 정리 함수를 거치지 않고 종료값 86으로 끝났다. PID 5는 이전 inode 4의 PID 1을 실제로 조회해 `ESRCH`를 받은 뒤 inode 5의 새 잠금을 확보했다. 같은 Mosaic가 재인증했고 Tiles가 기존 연결에서 다시 입력을 처리했다. 일반 바이너리의 대조 부팅도 정상 종료값 0으로 완료됐다. 이 결과는 지정한 AArch64 QEMU 구성에서 의도적으로 발생시킨 사용자 프로세스 종료를 다룬다.

Independent verification matched the original receipts, actual kernels and role images, all 12 captures and 460,800 pixel values, and the retained compiler inputs and two changed objects. 독립 검증에서는 실제 부팅 이미지와 프레임뿐 아니라 신뢰한 빌드에서 보관한 진단 소스 및 오브젝트 지문을 대조했다. [Independent verdict / 독립 검증 결과](https://github.com/Romanof123/JNOX/issues/475#issuecomment-7233716812)
