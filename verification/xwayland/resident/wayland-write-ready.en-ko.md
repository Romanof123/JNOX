# Resume a pending Wayland write / 보류된 Wayland 송신 재개

[Measured host controls, ten ordinary cold pairs and a planned rotation / 호스트 검사·일반 콜드 부팅 열 쌍·계획 교체 측정](evidence/write-ready-01/README.en-ko.md)

CHG-340 · REQ-015/024 · DES-009/013 · VER-015/024 · [Guest X11 acceptance #448](https://github.com/Romanof123/JNOX/issues/448)

The normal five-process guest can stall after Xwayland processes the first button. In one failed boot, the server's active pointer had processed button 1 and its Wayland write-wait flag was set. The existing port probed writability for 5 ms before flushing, then entered the server event loop with only a read notification on that socket. Draining the peer's receive queue can make the socket writable without making it readable. [Failed guest measurement](evidence/press-lifetime-01/README.en-ko.md)

The native server shall attempt its nonblocking flush and register for writable notification if the transport returns EAGAIN. A writable wake shall retry the pending flush and restore read-only interest on completion. A readable wake shall service the prepared Wayland read even while an outgoing write is pending. A write-only wake shall preserve the prepared read. The broker keeps its existing bounded stream queue.

The selected native server build applies the handler patch to Xwayland 24.1.6. The host regression driver extracts the dispatch functions from the selected build's `hw/xwayland/xwayland-screen.c` and compiles them with the C fixture. 호스트 회귀 검사는 빌드에 적용된 실제 디스패치 함수를 추출해 준비한 C 검사 코드와 함께 컴파일한다. [Handler patch](../wayland-write-ready.patch) · [Build recipe](../xkb-build.py) · [Regression driver](test_write_ready.py) · [C fixture](write_ready.c)

Verification includes a writable-only wake after backpressure, a read during pending output, repeated EAGAIN, and cold normal guest boots using both correct and incorrect credentials. Matching boots must show both complete 240 × 160 Mosaic frames, observe both tablet clicks, and reach the five specified terminal statuses. An authentication rejection must still return Mosaic 114 and server 0. The number of cold boots and each result belong in the measurement record.

기존 포트는 전송 전에 5 ms 동안 소켓 쓰기 가능 여부를 확인한 뒤 읽기 알림만 등록한 이벤트 루프로 돌아갔다. 수신 측이 버퍼를 비우면 새로 읽을 데이터가 없어도 송신이 가능해질 수 있다. 새 포트는 비차단 송신이 EAGAIN일 때 쓰기 알림을 등록하고, 실제로 쓸 수 있게 되면 재시도한다. 송신이 완료되면 쓰기 알림을 해제한다. 그동안 읽기 알림도 처리한다. 기본 게스트의 두 화면과 클릭, 정상 종료, 인증 거부를 각각 확인한다.
