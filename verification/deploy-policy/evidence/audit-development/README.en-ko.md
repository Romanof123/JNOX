# Development measurements for the IPC policy observer / IPC 정책 관찰 기능 개발 측정

**PASS on AArch64 QEMU virt.** A clean detached checkout of `e094bf539683a79ea4afa75d0777887f1661c4cb` (Git tree `580c206261abda84b7e3f97c5472ec5ac45f4098`) passed four audit-model tests, two packaging tests, four host policy tests, four audit guest boots and fourteen baseline boots. The guest used one Cortex-A72 CPU under QEMU 6.2.0 TCG. All four audit boots used the same kernel and three EL0 binaries. The build granted slot 1 observer access. [Source and run command](../../../../docs/security-policy-audit.en-ko.md) · [Compact receipts](receipts.json) · [Acceptance #496](https://github.com/Romanof123/JNOX/issues/496)

| Selected input / 입력 | Slot 1's observed policy / 운영자 조회 | Service call after 11 denials / 거부 11회 뒤 호출 | Final oldest, newest, lost / 보존 시작·끝·손실 |
| --- | --- | --- | --- |
| Signed, generation 13 | Active, routes [0, 4, 0] | Slot 2 received the request, slot 1 verified the reply | 4, 11, 3 |
| Signed, generation 14 | Active, routes [0, 0, 0] | EACCES | 5, 12, 4 |
| Missing firmware input | Restricted, reason 1 | EACCES | 5, 12, 4 |
| Failed signature check | Restricted, reason 5 | EACCES | 5, 12, 4 |

To repeat this run, check out public commit `e8bd535d61a0ffc7738d6c409593d72bf017bb09`. Its Git tree is identical to the locally measured tree above. 공개 재현 커밋은 실제로 빌드한 로컬 커밋과 같은 Git 트리를 가리킨다. 다음 명령은 새 결과 디렉터리를 사용한다. [Public reproduction source / 공개 재현 소스](https://github.com/Romanof123/JNOX/commit/e8bd535d61a0ffc7738d6c409593d72bf017bb09)

```sh
git checkout --detach e8bd535d61a0ffc7738d6c409593d72bf017bb09
flock "$JNOX_LAB_ROOT/run.lock" python3 verification/deploy-policy/verify_audit.py "$NEW_OUT" --generation 13
```

The host inspected each selected valid artifact and compared its identity, signed generation and named routes with the guest's SDK report. All four boots returned the immutable package identity `2fcb8cf910ec8cc5c542717ba801da7e3ff6c4fb31a86b7801b4940e29823333`. Slot 0 and the service in slot 2 each received EACCES for all four observer queries. Slot 0 made six denied calls to slot 1. Slot 1 made five denied calls to slot 0. At that point the operator read sequences 4–6 for the first caller and 7–11 for the second. Every record gave operation 21. Queries for evicted sequence 3 and future sequence 12 returned ENOENT. Reading all eight events preserved the ring bounds and loss count. The separate host-model test exercised 64-bit sequence exhaustion and loss saturation.

세대 13에서는 호스트에서 확인한 서명 정책과 앱이 읽은 패키지 신원·세대·경로가 일치했고, 거부 기록이 가득 찬 뒤에도 1번 앱의 정상 요청이 2번 서비스에 도착해 응답값까지 확인됐다. 세대 14에서는 같은 운영자가 상태와 기록을 읽었지만 서비스 호출 결과는 EACCES였다. 입력 누락과 서명 오류에서는 각각 제한 사유 1과 5가 관측됐다. 관찰 권한이 없는 0번 앱과 2번 서비스는 네 가지 조회 모두 EACCES를 받았다. 두 앱의 거부가 총 11회에 도달하자 최근 8개와 손실 3개가 보였고, 전체를 읽고 나서도 수치는 동일했다.

The baseline suite booted thirteen external policy variants and one statically routed control on this source. These development trials cover boot-time operation and volatile on-CPU observation. Hardware timing, durable audit retention and independent acceptance require separate evidence. 같은 소스에서 기본 정책 게스트 13회와 정적 경로 대조군 1회도 통과했다. 이 개발 측정의 범위는 단일 CPU 에뮬레이터와 부팅 중 메모리 기록이다. 실물 지연, 영구 보존 및 독립 검증 결과는 각각 별도 근거가 필요하다.
