# Public-source clean build and first-click timeout / 공개 소스 클린 빌드와 첫 클릭 시간 초과

The five-role guest built from the staged public source `d7d5fa4a1d50e65b1ff1f44286a2c4d67283da14` showed the initial Mosaic window and rejected a wrong credential on a separate cold boot. Its matching-credential boot timed out after the first tablet press. Successful redraw and shutdown on this freshly compiled server remain unverified. [Build, role hashes and both boot receipts](receipts.json)

공개용 소스 `d7d5fa4`를 처음부터 빌드한 일반 패키지에서 최초 Mosaic 창을 관측했다. 별도 부팅에서는 잘못된 인증이 거부됐다. 정상 인증 부팅은 첫 태블릿 누름 뒤 파란색 화면을 기다리다 시간 초과했다. 이 클린 빌드에서 첫 클릭 이후 다시 그리기와 정상 종료는 확인되지 않았다.

| Cold boot | Observed result |
| --- | --- |
| Wrong credential | Mosaic decoded the rejection and exited 114. Xwayland exited 0. |
| Matching credential | The server reached dispatch. All 38,400 pixels in the 240 × 160 coral crop at (48, 56) matched. The guest tablet acknowledged both motions, then `BTN_LEFT=1` and its `SYN_REPORT` through event 8. The observer timed out at `waiting for first ButtonPress redraw`, with no blue frame or recorded process exits. |

The matching receipt came from the normal package. It captures the driver acknowledgment; it does not record delivery of the click to Mosaic. The retained coral PPM has SHA-256 `8dad4a991fe4b5655b4b96d01db1fda83abb3abc2007611c40c8feb531eccd95` and the same RGB bytes as the previously published PNG. [Observed coral pixels](../five-02/mosaic-coral.png) · [PNG provenance](../five-02/README.en-ko.md)

정상 인증 부팅에서 게스트 태블릿 드라이버는 위치 이동 두 번과 왼쪽 버튼 누름을 확인했다. 일반 패키지의 기록으로는 Mosaic가 버튼을 받았는지 판정할 수 없다. 산호색 캡처는 기존 PNG와 픽셀이 일치했다. 파란색 캡처와 프로세스 종료 기록은 없었다.

## Build and source comparison / 빌드와 소스 대조

The full `native-exe-08` build finished link step 335/335 for Xwayland 24.1.6. Its original ELF is 10,831,544 bytes with SHA-256 `4cf3a9f7f7b4259e9756a5c2ce64a0aa14e00e2118ad63d0f74dbdf5f004a6c4`. The packaged ELF is 2,080,536 bytes with SHA-256 `1f23398ebb66e5d15437ecae971c3bc74992940ffdc154b6b635f367f1f9776c`. The image receipt covers three load segments and 5,423 code symbols. Both cold boots used kernel `96e89c7fb03e59730e3ce85eecbfdc27762ea56e525656926bd04045e7270a1d`.

The earlier normal package used a development server linked incrementally from a `75d5e37` build with two recompiled DIX objects. It passed three cold pairs with both frames and the expected terminal statuses. Both records describe their own server ELF and kernel. [Earlier incremental runs](../five-06-07/README.en-ko.md)

At integration `5bad896` and staged public source `d7d5fa4`, the compositor, broker, Mosaic, Tiles, kernel, drivers, SDK, packager, and resident observer sources match. The differing reference-probe and example files are outside the five-role build inputs. Comparing the two retained server build trees, including the development overrides for `touch.c` and `gestures.c`, gave identical contents for 712 C, header, assembly and Meson sources and all 16 generated headers.

Mosaic and Tiles have identical ELF hashes across the two normal packages. The compositor and broker have identical allocated file-backed sections. In the packaged Xwayland executables, 4,770 named functions of nonzero size have matching names, addresses and sizes. All 3,882 changed AArch64 words in `.text` differ only in immediate fields of ADD/SUB, ADR, ADRP or load/store instructions. The two differing printable strings of eight or more characters in `.rodata` are build paths to the DIX touch and gesture sources. These comparisons have not identified the cause of the missed redraw.

클린 빌드의 원본과 패키징한 Xwayland ELF, 커널은 위 해시로 식별한다. 앞선 증분 개발 빌드에서는 일반 패키지로 세 쌍의 콜드 부팅에 성공했다. 두 소스의 다섯 역할 실행 경로, 태블릿·컴포지터·커널·SDK·관찰기 구현이 일치한다. 기존 서버 빌드의 DIX 오브젝트에 사용된 소스까지 대조했을 때 원본·패치 소스 712개와 생성 헤더 16개도 각각 일치했다. 이번 비교에서 재그리기가 멈춘 원인은 확인되지 않았다. 독립 릴리스 재현, 실보드 실행 및 인증은 별도 과제로 남아 있다. [Guest acceptance #448](https://github.com/Romanof123/JNOX/issues/448)

Independent release reproduction, physical-board validation and certification remain open.
