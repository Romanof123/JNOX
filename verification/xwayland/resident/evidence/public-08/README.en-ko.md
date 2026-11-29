# Public-source clean build and cold-boot input results / 공개 소스 클린 빌드와 콜드 부팅 입력 결과

The normal five-role guest built from `d7d5fa4a1d50e65b1ff1f44286a2c4d67283da14` completed the full input and shutdown check on one of four consecutive matching-credential cold boots. The other three reached the coral window and timed out waiting for blue after the first press. All four corresponding wrong-credential boots recorded Mosaic 114 and Xwayland 0. [Source, artifacts and per-boot receipts](receipts.json)

공개용 소스로 클린 빌드한 일반 게스트에서 같은 커널로 네 쌍을 연속 콜드 부팅했다. 정상 인증 네 번 중 세 번째만 산호색·파란색 화면과 정상 종료를 모두 확인했다. 나머지 세 번은 산호색 창에서 첫 클릭 뒤 파란색을 기다리다 시간 초과했다. 잘못된 인증을 사용한 네 번은 모두 Mosaic 114, Xwayland 0으로 종료했다.

| Normal cold pair, in order | Matching credential | Wrong credential |
| --- | --- | --- |
| 1 · original observation | Coral, first press acknowledged, timed out waiting for blue. No exits recorded. | Mosaic 114, Xwayland 0 |
| 2 · first repeat | Coral, first press acknowledged, timed out waiting for blue. No exits recorded. | Mosaic 114, Xwayland 0 |
| 3 · witness observer, first pair | Coral then blue, 38,400/38,400 pixels each. After the second click, all terminal slot statuses matched `[0,0,72,0,0]`. | Mosaic 114, Xwayland 0 |
| 4 · witness observer, second pair | Coral, first press acknowledged, timed out waiting for blue. All 4,352 sampled accent pixels were coral. No exits recorded. | Mosaic 114, Xwayland 0 |

The guest tablet acknowledged the first button press through event 8 on all four matching boots. The first two used observer `d7d5fa4`. The last two used host observer `588f2ef1ea6cd1eaf7f8b62c225e30394d5d2bf9` with the same normal kernel and role binaries. Its new collection runs after a first-redraw timeout. On boot 4, the stopped scanout contained zero blue accent pixels outside Tiles and the pixel at (248, 188) was coral. The Wayland pointer witness reported `inconsistent-journal`, leaving socket delivery undetermined. The frame hashes match the retained captures. [Coral](../five-02/mosaic-coral.png) · [Blue](../five-02/mosaic-blue.png) · [PNG provenance](../five-02/README.en-ko.md)

마지막 두 쌍은 같은 일반 커널에 호스트 관찰기 `588f2ef`를 사용했다. 추가 수집은 첫 클릭 후 화면 갱신 시간이 만료된 뒤에만 실행한다. 네 번째 정상 인증 부팅에서 Tiles 영역 밖 강조색 4,352개가 모두 산호색이었고 (248, 188) 표본도 산호색이었다. Wayland 소켓 기록의 일관성 검사 결과로는 버튼 전달을 판정할 수 없었다.

### Diagnostic package / 입력 추적 패키지

A separate cold pair used the same fresh Xwayland ELF in the `public-09` input-diagnostic package, kernel `3a1c931f61896fae09445a0d77a8c1421314a4040e56d4ff57e62d4ffa56a713`. Its matching boot observed all ten input markers, from `XWL_ENTER_QUEUED` through `MOSAIC_DRAW_SENT`, and matched all 38,400 pixels in both frames. All five terminal statuses were `[0,0,72,0,0]`. Its wrong-credential boot recorded Mosaic 114 and Xwayland 0. [Diagnostic role hashes and marker sequence](receipts.json)

별도의 입력 추적 패키지 `public-09`는 같은 클린 빌드 Xwayland ELF를 사용했다. 이 패키지의 정상 인증 부팅은 컴포지터의 포인터 진입부터 Mosaic의 실제 버튼 수신과 그리기 요청 전송까지 열 단계와 두 화면 전부를 확인했다. 다섯 슬롯의 종료값도 기대값과 일치했다. 잘못된 인증 부팅은 Mosaic 114, Xwayland 0으로 종료했다.

## Build and source comparison / 빌드와 소스 대조

The full `native-exe-08` build finished link step 335/335 for Xwayland 24.1.6. Its original ELF is 10,831,544 bytes with SHA-256 `4cf3a9f7f7b4259e9756a5c2ce64a0aa14e00e2118ad63d0f74dbdf5f004a6c4`. The packaged ELF is 2,080,536 bytes with SHA-256 `1f23398ebb66e5d15437ecae971c3bc74992940ffdc154b6b635f367f1f9776c`. The image receipt covers three load segments and 5,423 code symbols. All eight normal cold boots used kernel `96e89c7fb03e59730e3ce85eecbfdc27762ea56e525656926bd04045e7270a1d`.

The earlier normal package used a development server linked incrementally from a `75d5e37` build with two recompiled DIX objects. It passed three cold pairs with both frames and the expected terminal statuses. Both records describe their own server ELF and kernel. [Earlier incremental runs](../five-06-07/README.en-ko.md)

At integration `5bad896` and staged public source `d7d5fa4`, the compositor, broker, Mosaic, Tiles, kernel, drivers, SDK, packager, and resident observer sources match. The differing reference-probe and example files are outside the five-role build inputs. Comparing the two retained server build trees, including the development overrides for `touch.c` and `gestures.c`, gave identical contents for 712 C, header, assembly and Meson sources and all 16 generated headers.

Mosaic and Tiles have identical ELF hashes across the two normal packages. The compositor and broker have identical allocated file-backed sections. In the packaged Xwayland executables, 4,770 named functions of nonzero size have matching names, addresses and sizes. All 3,882 changed AArch64 words in `.text` differ only in immediate fields of ADD/SUB, ADR, ADRP or load/store instructions. The two differing printable strings of eight or more characters in `.rodata` are build paths to the DIX touch and gesture sources. These comparisons have not identified the cause of the missed redraw.

클린 빌드의 원본과 패키징한 Xwayland ELF, 커널은 위 해시로 식별한다. 앞선 증분 개발 빌드에서는 일반 패키지로 세 쌍의 콜드 부팅에 성공했다. 두 소스의 다섯 역할 실행 경로, 태블릿·컴포지터·커널·SDK·관찰기 구현이 일치한다. 기존 서버 빌드의 DIX 오브젝트에 사용된 소스까지 대조했을 때 원본·패치 소스 712개와 생성 헤더 16개도 각각 일치했다. 이번 비교에서 재그리기가 멈춘 원인은 확인되지 않았다. 독립 릴리스 재현, 실보드 실행 및 인증은 별도 과제로 남아 있다. [Guest acceptance #448](https://github.com/Romanof123/JNOX/issues/448)

Independent release reproduction, physical-board validation and certification remain open.
