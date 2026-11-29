# First click on the pre-fix guest / 수정 전 게스트의 첫 클릭

The normal five-role kernel `96e89c7fb03e59730e3ce85eecbfdc27762ea56e525656926bd04045e7270a1d` came from `d7d5fa4`. The host collected these measurements after a first-redraw timeout. [Normal and diagnostic package history](../public-08/README.en-ko.md) · [Candidate write-ready design](../../wayland-write-ready.en-ko.md)

| Host observer | Guest observation | Observer receipt SHA-256 |
| --- | --- | --- |
| `5e817a5` | The compositor sent one complete left-button message to the Xwayland root at the requested coordinates after receiving its matching cursor serial. The root was in front and Tiles visible. The initial 240 × 160 frame matched. All 4,352 sampled accent pixels remained coral. | `c6beab046208efb83ad9ca97a852c386694c76bc1d0c57a1eecca30a076babaa` |
| `3e61245` | In a separate matching boot, the host sampled after 45 seconds with the button held. Xwayland's serial matched the press. The active device had posted and processed button 1, the master pointer reported it down, and the Wayland write-wait flag was set. All 4,352 sampled accent pixels remained coral. | `0e1ca8daf0068d9eb3f3e0535fc151bea8b7a46ec3e60963917f9b17ec62127c` |
| Wrong credential | Mosaic decoded the rejection and exited 114. Xwayland exited 0. | `c443e8953dd67c35ffa6198acbdc0a0f3197fecf6e7148e25fb5c7ff9b1fc2b4` |

The first observer paired socket traffic with the live accept after descriptor reuse. The second located the active pointer using the pinned server's `get_pointer_device()` rule and checked the server ELF and load segments against the package. The sample establishes server-side button processing and the write-wait state at that instant. The duration of the wait, Mosaic's receipt of the X11 event and the cause of the missed redraw remain unresolved.

같은 일반 커널에서 첫 관찰기는 재사용된 소켓을 실제 연결과 대응시켜, 합성기가 요청 좌표의 왼쪽 버튼 누름을 Xwayland로 보낸 것을 확인했다. 두 번째 관찰기는 별도 부팅에서 버튼을 누른 채 45초 뒤 서버 내부를 측정했다. 원본 서버의 장치 선택 규칙으로 찾은 활성 포인터와 마스터 포인터가 버튼 1을 처리했고, 측정 순간 Wayland 송신 대기 플래그가 켜져 있었다. 두 경우 모두 강조색 4,352픽셀은 산호색이었다. 송신 대기 시간과 Mosaic의 X11 이벤트 수신 여부, 화면 갱신이 멈춘 원인은 이 기록만으로 결정할 수 없다. [Guest acceptance #448](https://github.com/Romanof123/JNOX/issues/448)
