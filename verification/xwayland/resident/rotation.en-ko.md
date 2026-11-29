# Observe a planned resident rotation / 계획된 상주 서버 교체 관측

Use the Linux host and upstream server build described in the resident README. Select the six-process reconnect package explicitly. Both commands use the same exclusive lock. The normal five-role observer remains available through boot.py.

```sh
python3 verification/xwayland/resident/package.py "$server_build" "$work" "$lock" --boot-utc-seconds "$epoch" --xwayland-reconnect
python3 verification/xwayland/resident/rotation.py "$work" "$fresh_results" "$lock" --timeout 120
```

A passing run records the primary and successor first-syscall address spaces against the manifest, the same server image digest, one primary retirement and one successor admission. In each authenticated Mosaic session the observer checks the guest's setup, window and redraw callbacks, two stable 240 × 160 guest framebuffer crops and guest-acknowledged tablet input. The left panel changes from teal to purple across sessions. A second click closes each session. The Tiles probe must accept input in both generations. The compositor, Tiles, broker and Mosaic each have one first entry. The run ends only after the six expected terminal statuses.

`rotation.json` contains derived fields and hashes of measured guest crops. Timing is host monotonic time at observation and includes polling and the 200 ms stable-frame check. The timeout bounds the guest observation. The run uses temporary private files for authority, UART, tablet witness reads and RAMFB frames. A failed guest run returns a nonzero exit status and records its last stage and allowlisted evidence. This exercise covers an armed, normal retirement under QEMU.

Linux 호스트에서 동일한 잠금 파일로 패키지와 관측기를 차례대로 실행한다. 새 결과 디렉터리의 `rotation.json`에는 각 세션의 인증, 콜백, 실제 화면 해시, 입력 및 종료 결과가 기록된다. 시간 값은 호스트가 사건을 읽은 시각을 기준으로 하며, 상한은 시험 요구 시간이 아니라 관측 제한이다.

The observer saves the accepted 240 × 160 guest crops under `generation-1/` and `generation-2/`. Each receipt names the PPM and its SHA-256. 관측기는 게스트 화면에서 판정한 영역을 세대별 디렉터리에 저장하며 각 결과에 파일명과 SHA-256을 기록한다.

[Two measured cold boots and four guest captures / 두 차례 콜드 부팅 결과와 게스트 화면 네 장](evidence/rotation-01-02/README.en-ko.md)

## Server closes while Mosaic is connected / Mosaic 연결 중 서버 종료

Issue #475 has a separate six-process profile for a graceful server-first disconnect. Use fresh workspace and result directories:

```sh
python3 verification/xwayland/resident/package.py "$server_build" "$peer_work" "$lock" --boot-utc-seconds "$epoch" --xwayland-peer-eof
python3 verification/xwayland/resident/rotation.py "$peer_work" "$peer_results" "$lock" --peer-eof --timeout 120
```

Mosaic arms the dormant successor only after the primary has processed its first tablet-driven redraw. Mosaic keeps its X11 socket open and waits. The observer verifies the blue primary frame and restored focus, then sends the compositor's diagnostic `c` command. The compositor queues one ordinary `xdg_toplevel.close` on the visible, focused rootful Xwayland toplevel. A two-word compositor receipt identifies the connection slot and toplevel object. The regular rootful Xwayland close handler initiates shutdown. Mosaic must receive EOF on an X11 event boundary before it closes its own descriptor. An incomplete event, socket error, earlier EOF or second primary click fails the exercise.

The observer requires primary retirement, one standby admission, fresh authenticated X11 setup, redraw and input on the successor, and Tiles frame callbacks on its surviving Wayland connection. Both server slots use the same packaged ELF and startup vectors. The shared lock serializes this run with other guest work. The earlier two-boot record covers the planned last-client-close profile. This profile exercises an orderly server departure unexpected by the connected X11 app. Abrupt process faults, stale-lock recovery and hardware timing require separate evidence.

Mosaic는 1세대 서버에서 태블릿 입력에 따른 다시 그리기를 확인한 뒤 대기 서버 전환을 준비하고 X11 소켓을 열어 둔다. 관측기가 화면과 포커스를 확인하고 `c`를 보내면 컴포지터는 현재 포커스를 가진 Xwayland 창에 한 번만 표준 닫기 이벤트를 보낸다. 컴포지터의 연결 슬롯과 창 객체 번호, Mosaic가 자신의 소켓을 닫기 전에 받은 EOF, 기존 서버 종료와 대기 서버 진입을 각각 확인한다. X11 이벤트를 일부만 읽은 상태의 EOF나 두 번째 클릭은 실패로 처리한다. 같은 Mosaic가 2세대 서버에 다시 인증하여 화면과 입력을 복구하고, 기존 Tiles 연결에서 새 프레임 콜백을 받아야 통과한다. 이 시험의 범위는 서버가 정상 종료하는 동안 연결을 유지한 앱의 복구다. 비정상 프로세스 종료, 오래된 잠금 파일 복구와 실보드 시간 특성은 별도의 검증 항목이다.

Two cold boots of the same peer-EOF kernel at `3dae4a2` passed. In both boots the compositor recorded a close request for toplevel 12 on connection 0. The connected Mosaic recorded EOF, then completed a second authenticated session. Tiles processed new input in each generation. A third boot at the same revision passed the ordinary planned-rotation control. [Run identities and measured results](evidence/peer-close-01/receipts.json)

같은 커널을 두 번 부팅해 연결 중 서버 정상 종료와 재연결을 확인했다. 호스트에서 주 서버 종료를 관측한 시점부터 예비 서버의 첫 화면을 확인할 때까지 5.550초와 5.546초가 걸렸다. 같은 소스에서 기존 계획 교체도 통과했다(5.607초). 세 값에는 관측기의 샘플링과 화면 안정화 대기가 포함된다. 아래 화면은 첫 번째 부팅에서 게스트가 직접 그린 240×160 픽셀을 저장한 것이다.

| Frame / 화면 | Primary server / 주 서버 | Successor / 예비 서버 |
| --- | --- | --- |
| Initial scene / 첫 화면 | ![Primary before input](evidence/peer-close-01/generation-1-coral.png) | ![Successor before input](evidence/peer-close-01/generation-2-coral.png) |
| After tablet input / 입력 후 | ![Primary after input](evidence/peer-close-01/generation-1-blue.png) | ![Successor after input](evidence/peer-close-01/generation-2-blue.png) |

## Self-exit with a stale display lock / 서버 자체 종료 후 잠금 복구

Build the [primary-loss fixture](../primary-loss/README.en-ko.md) and use fresh package and results directories. One command holds the shared lock across packaging and the guest run.

```sh
python3 verification/xwayland/resident/rotation.py "$loss_work" "$loss_results" "$lock" --primary-loss --package-from "$fixture" --boot-utc-seconds "$epoch" --timeout 120
```

Both server slots receive the same identified diagnostic ELF and startup arguments. The package verifies the fixture build receipt and loaded ELF, and the observer repeats the profile check against the packaged image. The ordinary profiles reject the diagnostic ELF. Mosaic keeps its authenticated X11 connection open. At the ordinary focused close event, the fixture in PID 1 checks its display lock and exits with status 86 before unlinking it. The observer checks the initially empty witnesses, the retired PID 1 lock identity, and the successor's upstream lock path. PID 5 must read the same old inode with owner PID 1, observe `ESRCH`, acquire a distinct inode with owner PID 5, authenticate Mosaic and serve its second window. The existing frame, tablet, surviving Tiles and six terminal status checks also apply. The result identifies the diagnostic build; a passing observation covers a deliberately triggered user-process self-exit in this guest.

진단용 서버를 빌드한 뒤 위 명령을 실행한다. 패키징과 게스트 검증은 하나의 공유 잠금을 사용한다. PID 1이 화면 잠금 파일을 유지한 채 상태 86으로 자체 종료하면, PID 5는 동일한 기존 inode에서 PID 1을 읽고 `ESRCH`를 확인한 뒤 자신의 PID로 새 inode를 확보해야 한다. 관측기는 두 서버에 같은 진단 ELF가 들어갔는지, Mosaic가 EOF를 받은 뒤 다시 인증해 화면과 입력을 복구했는지, Tiles가 기존 연결을 유지했는지 확인한다. 시험 범위는 이 게스트의 진단용 자체 종료와 후속 복구다.
