# Two resident Xwayland rotations / 상주 Xwayland 교체 두 차례

Two cold AArch64 QEMU boots completed the planned rotation using the same guest kernel and server ELF. In each boot, Mosaic PID 4 authenticated and painted through primary PID 1, closed its first session after input, and authenticated again through successor PID 5. The kernel reported one retirement of PID 1 and one admission of PID 5. The two servers entered with distinct TTBR0 and ASID values. Fresh QA confirmed the first run. The [receipt](receipt.json) records both observer revisions, identities and four matching screen hashes.

| Observer | Host time from observed primary retirement to validated successor frame |
| --- | --- |
| Run 1, 43b408c | 5.545 s |
| Run 2, c0f2f47 | 5.529 s |

The host sampled a monotonic clock. These intervals include polling and the 200 ms scanout stability check. Each crop below contains all 38,400 RGB pixels from the corresponding run 2 guest frame. Both boots matched the same PPM hashes. Each first tablet press changed the lower-right panel from coral to blue. Purple on the left identifies the new session.

| Server | Before tablet press | After tablet press |
| --- | --- | --- |
| Primary | ![Primary coral](generation-1-coral.png) | ![Primary blue](generation-1-blue.png) |
| Successor | ![Successor coral](generation-2-coral.png) | ![Successor blue](generation-2-blue.png) |

Tiles accepted an X key press and release before and after replacement. Its configure serial stayed at 7, while commits and completed frame callbacks advanced from 1 to 2 to 3 in each boot. These are two sampled responses on the existing client. No input was sampled during the interval between servers. The previous armed and unarmed admission controls exercise the broker separately. Unexpected primary failure, stale or occupied locks and exhausted replacement remain separate controls. The measurements apply to QEMU. The issues remain open. [Admission controls](../../admission.en-ko.md) · [Replacement design](../../replacement.en-ko.md) · [#412](https://github.com/Romanof123/JNOX/issues/412) · [#448](https://github.com/Romanof123/JNOX/issues/448) · [#475](https://github.com/Romanof123/JNOX/issues/475)

같은 게스트 커널과 서버 ELF를 사용한 AArch64 QEMU 콜드 부팅 두 번에서 계획된 교체가 완료됐다. Mosaic PID 4는 주 서버 PID 1에서 인증과 화면 출력을 마친 뒤 입력에 따라 첫 세션을 닫았다. 커널이 PID 1을 종료 처리하고 다른 주소 공간의 예비 서버 PID 5를 한 번 승인하자 같은 Mosaic 프로세스가 다시 인증하고 새 창을 그렸다. 호스트가 종료를 관측한 뒤 다음 화면을 검증할 때까지 각각 5.545초와 5.529초가 걸렸다. 이 값에는 폴링과 화면 안정성 확인 200 ms가 포함된다.

표의 네 PNG는 두 번째 부팅의 실제 게스트 화면을 잘라 RGB 값을 그대로 보존한 것이다. 첫 부팅에서도 네 장 모두 같은 해시가 나왔다. 두 세대 모두 태블릿 누름 뒤 오른쪽 아래가 파란색으로 바뀌었고, 왼쪽 보라색은 새 세션을 구별한다. Tiles는 교체 전후 키 입력에 응답했으며 설정 일련번호가 유지된 상태에서 프레임 콜백이 1→2→3으로 증가했다. 두 서버 사이의 공백 구간에는 입력을 측정하지 않았다. 비정상 종료와 잠금 충돌, 교체 횟수 소진, 실기기 동작은 별도 검증 항목이다.
