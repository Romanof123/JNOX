# Mosaic redraw and clean shutdown after a blocked write / 송신 대기 수정 후 Mosaic 화면 갱신과 정상 종료

The ordinary five-role AArch64 QEMU package completed **10 consecutive cold-boot pairs**. In every matching-credential boot, Mosaic displayed a coral window, changed it to blue after the first emulated tablet click and closed after the second. The server and Mosaic exited 0. In every wrong-credential boot, Mosaic decoded the rejection and exited 114, and Xwayland exited 0. The observer recorded all 20 outcomes against the same kernel. [Per-boot receipts, source revisions and artifact hashes](receipts.json)

일반 다섯 역할 AArch64 QEMU 패키지에서 같은 커널로 정상 인증과 인증 거부를 한 쌍씩 열 번 연속 콜드 부팅했다. 정상 인증 열 번 모두 첫 태블릿 클릭 뒤 산호색 창이 파란색으로 바뀌고 두 번째 클릭 뒤 창이 닫혔다. Xwayland와 Mosaic는 모두 0으로 종료했다. 잘못된 인증 열 번 모두 Mosaic가 거부 응답을 해석해 114로 종료했고 Xwayland는 0으로 종료했다.

Each pair has its own run directory. The ten matching receipts contain independent tablet timestamps and have ten distinct hashes. Wrong-credential receipts end after Mosaic and Xwayland exit and contain no per-run timestamp, so their JSON bytes and hashes are identical across the ten cold boots. 인증 거부 기록은 두 프로세스의 종료 직후 끝나며 개별 시각을 담지 않아 열 개의 파일 해시가 같다. 정상 인증 기록은 열 개 모두 서로 다른 해시다.

| Before the first click / 첫 클릭 전 | After the first click / 첫 클릭 후 |
| --- | --- |
| ![Coral window from the first matching cold boot](mosaic-coral.png) | ![Blue window from the same guest after the first tablet click](mosaic-blue.png) |

These PNGs were encoded from the first successful matching boot's retained 240 × 160 PPM crops at (48, 56). Each frame matched the expected 38,400 pixels over two observations at least 200 ms apart. The PNGs contain only IHDR, IDAT and IEND chunks. An independent Pillow decode reproduced all 115,200 RGB bytes of each captured crop. All ten matching runs produced the same two PPM digests and all five terminal statuses, `[0,0,72,0,0]` in compositor, Xwayland, Tiles, broker, Mosaic order. Tiles status 72 is the expected exit when the compositor closes. The ordinary package granted console output only to server slot 1.

위 PNG는 이번 수정 후 첫 정상 인증 부팅에서 직접 저장한 PPM으로 만들었다. 두 화면 모두 (48, 56)의 240 × 160 영역에서 38,400픽셀 전체가 일치했다. 별도 디코더로 PNG를 다시 읽어 원본 RGB 115,200바이트와 각각 대조했다. 정상 인증 열 번 모두 다섯 슬롯의 종료값이 `[0,0,72,0,0]`이었다.

## Previous failure and source controls / 수정 전 실패와 소스 검사

In a separate pre-fix package from `0ccc05f0df763c80d03838df19d497d3981a5b35`, the Mosaic fixture recorded that it read and accepted the X11 button and sent the blue draw requests. It used process-local flags and had no console grant. At timeout all 4,352 accent pixels outside Tiles were coral, zero were blue, and the Wayland journal had a partial incoming request. The matching boot recorded no exits. Its wrong-credential control returned Mosaic 114 and Xwayland 0. The earlier ordinary kernel also showed intermittent redraws. [Earlier four ordinary cold pairs](../public-08/README.en-ko.md) · [Pre-fix server-side observations](../press-lifetime-01/README.en-ko.md)

수정 전 진단 패키지에서 Mosaic는 첫 X11 버튼을 읽고 허용한 뒤 파란색 그리기 요청을 보냈다. 프로세스 내부 플래그로 확인했고 Mosaic에 콘솔 권한을 추가하지 않았다. 시간 초과 시 Tiles 밖 강조색 4,352개는 전부 산호색이었고 합성기에서 읽은 Wayland 요청은 일부만 도착해 있었다.

The native server now subscribes to write readiness when `wl_display_flush` returns EAGAIN, retries pending output on that notification and returns to read-only interest when output drains. The host control extracted the real dispatch code from the selected server sources. The old code failed the read-and-write registration assertion. The corrected code passed writable-only wakeup, readable input under backpressure, combined readiness and idle handling. [Design and patch](../../wayland-write-ready.en-ko.md) · [Host control driver](../../test_write_ready.py)

비차단 송신이 EAGAIN이면 서버가 쓰기 가능 알림을 등록하고, 소켓이 준비되면 보류한 데이터를 다시 보낸다. 실제 서버 소스에서 추출한 디스패치 함수를 비교했을 때 이전 코드는 읽기·쓰기 알림 등록 검사에서 실패했다. 수정본은 쓰기 단독 알림, 송신 대기 중 읽기, 읽기·쓰기 동시 알림, 유휴 상태 검사를 통과했다.

## Build and package identity / 빌드와 패키지 식별

The fresh `448-full-native-write-ready-01` server build completed link step 335/335 from integration source `0d24d038cb7dc5985b9bca53647828600a4e1e8e`. The guest, package and normal observer used the publication candidate `4ca8a3c17abfeec553b0c5b53eba8c2854030573`. The native patch, build recipe and packaged runtime inputs match between those revisions. The ordinary observer is identified separately. 소스 전체 링크는 `0d24d03`에서 완료했고, 일반 게스트 패키징과 관찰에는 같은 런타임 입력을 담은 공개용 후보 `4ca8a3c`를 사용했다.

| Artifact | SHA-256 |
| --- | --- |
| Original linked server, 10,831,656 bytes | `6c60a819b55214a48e4ef79c88a2400c833b19752b90a9ed3e2cfe96adf8be5c` |
| Packaged server, 2,080,544 bytes | `a5b1419e2271d86920aa8a329c1989572cbd315312328858926aed7df0578acb` |
| Ordinary kernel used for all 20 boots | `d3651b0ef50e7bf064479eb1b5eaf8c29f03a045e3f526240bbe29a04562933d` |

## Compatibility with planned replacement / 계획된 서버 교체 호환성

A separate six-role package from `1b75095ca55164a96739bff73e20aa4e29f258fa` used the same packaged Xwayland ELF for both server generations. The planned rotation observed coral and blue for each generation, 38,400 matched pixels per frame. The retained PPMs match all four receipt hashes. Tiles' accepted X presses increased from 1 to 2 and its callbacks from 2 to 3. All six terminal statuses were `[0,0,72,0,0,0]`. The host measured **5.577 seconds** from primary retirement to observation of the successor frame, including polling and frame stability. The rotation kernel was `b28c173a23f93786c3b536e20b54c8f6492212a96f37a1117aa593135d963bbe`. [Separate rotation issue #475](https://github.com/Romanof123/JNOX/issues/475)

별도 여섯 역할 게스트에서 같은 서버 ELF로 계획된 교체를 한 번 수행했다. 교체 전후 두 세대에서 산호색·파란색 네 화면의 픽셀이 모두 일치했고, Tiles의 입력과 콜백도 이어졌다. 5.577초는 호스트의 폴링과 화면 안정성 확인을 포함해 측정한 시간이다. 이번 범위는 AArch64 QEMU이며 실보드 실행과 독립 릴리스 인증은 별도다. [Five-role guest acceptance #448](https://github.com/Romanof123/JNOX/issues/448)

The ten ordinary pairs and the separate planned rotation are AArch64 QEMU measurements. Physical-board behavior and independent release certification remain unverified.
