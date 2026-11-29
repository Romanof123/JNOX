# Independent AArch64 acceptance

**PASS.** Four cold boots covered a valid policy, a signed policy that revoked service access, a missing policy, and restoration of the valid policy. The complete kernel and three application hashes are pinned per run. Across the boots the independent probe checked 54 denied IPC calls, 32 denied audit queries from unauthorized slots, 64 reads of retained records, 40 lookups of evicted records and four server-confirmed replies. [Per-boot results](result.json)

**독립 검증 통과.** 운영자를 슬롯 0으로 바꾸고 유효 정책, 권한을 회수한 정책, 정책 누락, 유효 정책 복원 순으로 가상 머신을 새로 부팅했다. 서로 다른 두 앱이 낸 거부 기록 13개 중 최근 8개만 남고 손실 5개가 정확히 조회됐다. 운영 권한이 없는 두 슬롯의 감사 조회는 모두 거부됐다. 정상 정책을 설치하거나 복원한 부팅에서는 기록이 가득 차기 전후에도 일반 앱의 정당한 요청을 서비스가 수신하고 응답했다. 아래 명령으로 공개 소스와 별도 작성한 시험 앱을 사용해 재현한다. 실물 매체, 재부팅 간 기록 보존 및 64비트 순번 고갈은 이번 게스트 시험의 범위 밖이다.

Run on Linux with the native AArch64 prerequisites, OpenSSL and qemu-system-aarch64. Set SOURCE to a clean local checkout at public commit e8bd535d61a0ffc7738d6c409593d72bf017bb09 and FIXTURE to the directory containing this replay and probe. The runner verifies the complete source tree before building. It replaces the example guest probe in a temporary clone and keeps the production kernel and SDK at the pinned revision.

```sh
python3 "$FIXTURE/replay.py" "$SOURCE" result.json
```

The package assigns the operator to slot 0. FIFO priorities run slot 1 first, producing seven 1→0 denials, then slot 0 produces six 0→1 denials. The guest checks events 6–13 twice, including both actor and target, operation 21 and loss count 5. Slot 1 and the server each try all four selectors. Every successful service exchange checks the response at the caller and the request at the server. Two successful exchanges bracket the overflow on the initial and recovered boot. A fresh signing key per run changes signed artifact and kernel hashes.
