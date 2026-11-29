# X11 display lock ownership / X11 디스플레이 잠금 소유자

Two cold boots exercise the upstream Xwayland 24.1.6 `LockServer` and `UnlockServer` on the native AArch64 broker's volatile `/tmp`. Both use the same server image and resident startup arguments. The seeder creates files representing a previous owner. In the stale case that process exits normally. In the occupied case it stays alive through refusal. An unexpected Xwayland death with surviving clients still needs its own run. [Replacement design](../resident/replacement.en-ko.md) · [#475](https://github.com/Romanof123/JNOX/issues/475)

두 번의 콜드 부팅에서 동일한 실제 Xwayland의 잠금 획득과 해제를 관찰한다. 이전 소유자 역할은 잠금 파일을 직접 만든 뒤 정상 종료하거나, 서버의 점유 거부가 확인될 때까지 실행 상태를 유지한다. 이전 Xwayland가 비정상 종료하면서 파일을 남기는 경우는 별도 검증 대상이다.

| Slot / 역할 | Guest activity / 관찰 항목 |
| --- | --- |
| 0 · compositor | Original native Wayland service. The host sends its normal quit key after the file and server-exit checks. / 파일 검사와 서버 종료 확인 뒤 정상 종료 키를 받는다. |
| 1 · Xwayland | The upstream server owns the X11 socket directory. Public PID 1 uses the regular server authority grant. / 공개 PID 1의 원본 서버가 X11 소켓 디렉터리와 서버 인증 자료를 사용한다. |
| 2 · lock owner | Public PID 2 creates `/tmp/.X0-lock` exclusively, writes nine spaces, the digit 2 and a newline, then applies mode 0444. Stale also seeds `/tmp/.tX0-lock` with `old-temp\n`. / 잠금 파일은 11바이트이며 stale 부팅에서는 구분 가능한 임시 파일도 만든다. |
| 3 · broker | Ordinary five-client-profile socket/tmpfs service. Handles cross-process reads, unlink, hard link and descriptor retirement. / 기존 5역할 프로필의 브로커가 실제 파일과 소켓 수명을 관리한다. |
| 4 · observer | Read-only mount grant and the existing client authority grant. Holds the original descriptors, queries positive PIDs with signal zero, and authenticates an X11 connection in stale mode. / 원래 파일을 열어 둔 상태에서 읽기 전용으로 검사하고, stale의 경우 실제 인증 연결을 확인한다. |

Only the fixture package declares the extra mount grants for slots 2 and 4. FIFO priorities schedule the owner and observer before the server. The host requires the precheck marker before the server's first syscall in each boot. All file checks run inside the guest. The server, broker and compositor receive no added test instrumentation. [Guest assertions](probe.c) · [Packager and observer](guest.py)

전용 시험 패키지에서만 슬롯 2에 쓰기, 슬롯 4에 읽기 권한을 부여한다. FIFO 우선순위로 두 역할이 서버보다 먼저 시작하게 하고, 호스트는 첫 서버 시스템 호출 전에 관찰자가 사전 검사를 마쳤는지 확인한다.

| Case / 구분 | Evidence required for success / 합격 조건 |
| --- | --- |
| Stale / 종료한 소유자 | PID 2 retires before PID 1 starts. Slot 4 expects `kill(2, 0)` to fail with `ESRCH`. After X11 SetupSuccess, the permanent name has a third inode, mode 0444, one link and exactly the PID 1 record. Both held seed files retain their bytes with zero links and the temporary pathname is absent. The observer disconnects. PID 1 exits 0 and the new inode loses its last link. Both names must be absent. Slot exits 0–4 must be `[0, 0, 90, 0, 91]`. |
| Live / 살아 있는 소유자 | Slot 4 observes `EPERM` for `kill(2, 0)` both before and after the upstream occupied-display refusal. PID 1 exits 1. The reopened and held permanent files must have the same inode, single link, mode and original 11 bytes through EOF. The temporary pathname and X11 listener must be absent. The owner retires after the observer. Slot exits must be `[0, 1, 90, 0, 91]`. |

stale에서는 원래 두 inode의 링크 수가 0이 되며, 실제 인증 연결 중 새 잠금 파일의 PID 1과 다른 inode를 확인한다. 마지막 연결 종료 후 두 경로가 모두 사라져야 한다. live에서는 기존 프로세스의 존재와 원래 inode·바이트 보존, 서버의 점유 거부 문구와 종료값 1, 임시 파일 및 리스너의 부재를 함께 확인한다.

The original `os/utils.c` opens an occupied name with `O_RDONLY | O_NOFOLLOW` before reading the PID. The existing native ELF passed flag value 1048576 to the graphics adapter. That adapter rejected the flag before reading the file. The updated adapter accepts it because every node in this mount is a regular file or directory. Hard links still name the same inode. The full ELF route also exercises PID lookup, X11 authentication and teardown. A separately linked lock-function driver would omit those startup and teardown paths. [Adapter](../../../sdk/native-aarch64/graphics/os/tmpfs.c) · [Mount node types](../../../services/socket/src/tmpfs/tree.rs)

원본 함수는 기존 잠금을 읽을 때 `O_NOFOLLOW`를 사용한다. 해당 플래그를 거부하던 그래픽 어댑터를 수정했다. 대상 tmpfs에는 일반 파일과 디렉터리만 존재한다. 전체 서버 실행으로 실제 인증·종료 경로까지 검사한다.

## Serial acceptance / 직렬 실행

Use fresh Linux output directories and the pinned native build inputs from the [resident procedure](../resident/README.en-ko.md). The server driver and the fixture each acquire the same exclusive lock. The server driver verifies the OS archive SHA-256 `e4cca1e65223b687464c214d46451eb8dcc7f30a581433fc3c374fb09a87b889` measured in the PM's `475-lock-os-01` build. `SERVER_OUT/server` must contain the new link receipt.

```sh
JNOX_NATIVE_XAUTHORITY=1 bash verification/xwayland/server-lab.sh "$SERVER_OUT" HEAD \
  --selected-xkm services/wayland/src/input.rs "$XKBCOMP_DEB" "$LIBXKBFILE_DEB"
python3 verification/xwayland/lock-owner/guest.py "$SERVER_OUT/server" "$LOCK_CONTROLS" \
  "$JNOX_LAB_ROOT/run.lock" --timeout 120
```

The runner verifies each packaged role's ELF hash and the five guest image banners. It records the server link and load-image identities in `server-image.json`. Each case produces `stale/result.json` or `live/result.json` with its kernel hash, role hashes, bounded event names and exits. A pass requires `completed: true` in both. Credentials and raw guest output are confined to the temporary directory. At fixture submission, the OS archive had been measured and both guest outcomes were pending.

새 출력 경로와 공용 잠금을 사용한다. 두 결과 파일에서 모두 `completed: true`여야 한다. 역할별 ELF 해시, 종료값과 관찰 표식만 결과에 보존하며 인증 자료와 원본 UART는 임시 디렉터리에서 처리한다. 하네스 제출 시점에는 OS 아카이브 해시가 측정되었고 게스트 두 건은 실행 대기 상태다.

## AArch64 QEMU results / 가상 게스트 실측 결과

The full native server build at `0c457cb` linked Xwayland in step 335 of 335. The lock fixtures at `cf7bcd6` used its stripped server ELF `e9c494117d6bd0f0a99a8a922cd511edf23ecdcebcf9f98f40e964309756f7f6`. The observer opened the original file before Xwayland entered. [Measured control receipts](measured-controls.json)

| Prior owner / 이전 소유자 | Previous server / 이전 서버 | Updated server / 수정 서버 |
| --- | --- | --- |
| Retired PID 2 / 종료됨 | Lock read failed, Xwayland exited 1. | Created a new lock for PID 1, authenticated the observer, and removed its lock on exit 0. Both old files had link count zero on their held descriptors. |
| Live PID 2 / 실행 중 | Lock read failed. The file survived, but the occupied-display diagnostic was absent. | Issued the occupied-display refusal and exited 1. PID 2 stayed alive, the original inode, mode and 11 bytes survived, and the X11 socket was absent. |

The old and updated runs used the same committed fixture and identical C probe ELF. The Rust compositor and broker were rebuilt in separate output directories and their ELF hashes differ. The two updated controls shared all five role images. A separate planned rotation of the updated server authenticated Mosaic on both server generations, matched all 38,400 pixels in each of four captures, and recorded Tiles input counts 1 then 2. The observed 5.574 seconds from primary retirement to the first successor frame includes host sampling and frame stabilization.

종료된 소유자의 잠금은 새 서버가 인계한 뒤 인증 연결과 정상 정리까지 통과했다. 소유자가 살아 있으면 서버가 점유 중임을 판정했고, 기존 잠금의 inode·권한·11바이트는 유지됐다. 이전 서버 대조군은 두 조건 모두 잠금 읽기에 실패했다. 별도 6역할 게스트에서는 같은 Mosaic가 재인증했고, 교체 전후의 화면 네 장과 Tiles 입력을 확인했다. 두 잠금 시험에서 이전 소유자는 시험 프로세스였다. 실행 중인 Xwayland 자체의 갑작스러운 고장과 실물 보드에서의 복구 시간은 별도 검증 항목이다. [교체 시험](../resident/rotation.en-ko.md)

Independent read-only review matched all eight original receipts and packaged kernels, including three one-shot controls, four lock controls, and one planned rotation. Each of the four planned-rotation PPMs passed the independent pixel comparison. 독립 검증자가 원본 기록 8건과 커널을 대조하고 네 화면의 모든 픽셀을 확인했다. [Verdict / 독립 검증 결과](https://github.com/Romanof123/JNOX/issues/475#issuecomment-7233446203)
