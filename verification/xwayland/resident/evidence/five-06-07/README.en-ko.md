# Mosaic clean shutdown in the five-role guest / 다섯 역할 게스트의 Mosaic 정상 종료

The normal AArch64 QEMU package completed three pairs of cold boots using the same kernel. Each matching-credential boot displayed Mosaic's coral window, turned it blue after the first emulated tablet click, and destroyed it after the second click. Mosaic and the original Xwayland 24.1.6 server both exited 0. Each wrong-credential boot observed Mosaic 114 and Xwayland 0. The observer ended that case after those two exits. [Per-boot measurements and artifact SHA-256 values](receipts.json)

일반 AArch64 QEMU 패키지에서 같은 커널로 정상 인증 세 번과 잘못된 인증 세 번을 각각 새로 부팅했다. 정상 인증 세 번 모두 첫 가상 태블릿 클릭 후 산호색 창이 파란색으로 바뀌었고, 두 번째 클릭으로 창이 닫힌 뒤 Mosaic와 Xwayland가 각각 0으로 종료했다. 인증 거부 세 번 모두 Mosaic가 114, Xwayland가 0으로 종료했다.

| Guest package | Cold boot pairs | Matching case | Wrong credential |
| --- | --- | --- | --- |
| Normal, five-07 | 3 | 38,400/38,400 coral then blue pixels in each run. Terminal slot statuses `[0,0,72,0,0]` in each run. | Mosaic 114, Xwayland 0 on all three boots. |
| With input diagnostics, five-06 | 1 | Same two measured frames and five terminal statuses. The compositor routed one bound pointer's press to Xwayland. Mosaic received the X11 button event and submitted its redraw. | Mosaic 114, Xwayland 0. |

The five terminal statuses are ordered by slot (compositor, Xwayland, Tiles, broker, Mosaic). The observer expects Tiles status 72 when it asks the compositor to quit. The diagnostic package also reported the cursor round trip, button enqueue, socket flush and Mosaic acceptance. Normal packages omit these optional input markers. [Observer](../../boot.py) · [Diagnostic selection](../../package.py)

정상 종료 검사는 슬롯 순서대로 합성기 0, Xwayland 0, Tiles 72, 브로커 0, Mosaic 0을 기대한다. 입력 추적을 켠 별도 패키지에서도 정상 인증과 인증 거부를 한 번씩 관측했다. 추적 패키지에서는 합성기의 포인터 전달, 소켓 쓰기, Mosaic의 실제 버튼 수신과 그리기 요청까지 기록했다.

## Pixel evidence / 픽셀 증거

Each matching boot observed the 240 × 160 crop at (48, 56) twice at least 200 ms apart for each color. All four sets of retained PPMs have the same SHA-256 values and decoded RGB bytes as the earlier captures below. The JSON records the hashes for every run. [Previous captures and PNG encoding provenance](../five-02/README.en-ko.md)

| Initial Mosaic / 최초 창 | After the first tablet click / 첫 클릭 후 |
| --- | --- |
| ![Coral Mosaic crop](../five-02/mosaic-coral.png) | ![Blue Mosaic crop](../five-02/mosaic-blue.png) |

네 번의 정상 인증 부팅에서 각각 얻은 산호색·파란색 PPM을 해시로 대조했다. 위 PNG는 앞선 부팅에서 저장한 이미지이며, 새로 관측한 화면과 픽셀 내용이 일치한다.

## Source and artifact identity / 소스와 실행 파일

The package used integration source `5bad89663d06b35740c7c4554dc04a414027c343`. The development server was linked incrementally from the existing `75d5e3785a9103238a9d4dada2ec7df3ef439c3a` build with two recompiled DIX members. The touch object from `f269cb4` has SHA-256 `530202b07ea56a2edf97d1586dfd5712f178b9a2fd1b0b1834ef09d2c5ad6ec8`. The gesture object from `5bad896` has SHA-256 `d1a41bf89c1030b077c97a88facfa5c377eb0a96298e24075143982bc8afaa8c`. The server ELF's linked heap spans `0x5ccff0` to `0x7ccff0` (2,097,152 bytes).

| Artifact | SHA-256 |
| --- | --- |
| Incrementally linked Xwayland | `01d600a7c0eb3c3c1117f81b1b6590278a25a39ccc0cbf060dc98d6086dfadc4` |
| Packaged Xwayland used by both profiles | `75489da04759ea05a4cdb974a8792278a8cf673ce180433ce4216a48e26778ef` |
| Normal kernel, five-07 | `8817dbd0841823c2ee195824df4748793fc27e44f415f3639aac5ebedb438741` |
| Input-diagnostic kernel, five-06 | `e7ce4124441aab68ac0f258e8c89fe4161a87aaf5cb795ee65a5aaa62c295617` |

The preceding diagnostic package, kernel `e3ccfe5ceb8367677c291dcafef8c1b72a229c5a291029ea0837eaaa8c6ad2ae`, reached an allocation failure in `GestureListenerGone` after the Mosaic client exited. Its matching receipts recorded Mosaic 0 and Xwayland 1. The gesture fix removes an unused temporary event allocation. An earlier touch-listener failure, first-run server exit 1 and an input timeout remain recorded. [Gesture fix](../../../gesture-listener-cleanup.patch) · [Touch-listener history](../../memory.en-ko.md) · [Earlier input and shutdown receipts](../five-02/README.en-ko.md)

개발 서버는 `75d5e37`에서 실제로 컴파일한 빌드에 DIX의 터치·제스처 오브젝트 두 개를 교체해 링크했다. ELF 심볼에서 확인한 힙 크기는 2 MiB다. 직전 진단 빌드에서는 Mosaic가 0으로 종료한 뒤 `GestureListenerGone`의 메모리 할당 실패로 서버가 1로 종료했다. 사용되지 않는 이벤트 목록 할당을 제거한 뒤 위 결과를 얻었다.

These measurements cover five-role QEMU development packages. Independent clean release reproduction, physical-board execution and certification remain open. Six-role server replacement is a design proposal tracked separately. [Five-role acceptance #448](https://github.com/Romanof123/JNOX/issues/448) · [Replacement design #475](https://github.com/Romanof123/JNOX/issues/475)

이 기록은 다섯 역할 QEMU 개발 패키지의 측정이다. 독립적인 릴리스 클린 빌드와 재현, 실보드 실행, 인증은 별도 과제로 남아 있다. 여섯 역할 서버 교체는 #475에서 설계안으로 추적한다.
