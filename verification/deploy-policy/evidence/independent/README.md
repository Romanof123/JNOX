# Independent AArch64 IPC verification / 독립 IPC 검증

Eight serial cold boots completed on QEMU 6.2.0 with one Cortex-A72 CPU under TCG. One native package carried the two distinct client ELFs and the echo service. Package hashes were checked following each run. Each allowed client returned a reply after the service logged receipt. Each denied client reported EACCES. Both peer-to-peer probes reported EACCES in every boot.

QEMU에서 동일한 커널과 앱으로 여덟 번 콜드 부팅했다. 허용된 클라이언트는 서비스 수신 후 응답을 받았고, 거부된 클라이언트는 EACCES를 기록했다. 모든 부팅에서 클라이언트 간 직접 호출도 거부됐다.

| Boot / 순서 | Policy / 정책 | Kernel decision / 커널 판정 | Slot 0 → 2 | Slot 1 → 2 |
|---|---|---|---|---|
| 1 | Generation 29 | Accepted / 적용 | EACCES | REPLY |
| 2 | Generation 17 | Accepted / 적용 | REPLY | EACCES |
| 3 | Independent untrusted signer | Denied / 거부 | EACCES | EACCES |
| 4 | Generation 16, trusted | Denied / 거부 | EACCES | EACCES |
| 5 | Generation 35, empty grants | Accepted / 적용 | EACCES | EACCES |
| 6 | Trusted signature for different identities | Denied / 거부 | EACCES | EACCES |
| 7 | Absent fw_cfg artifact | Denied / 거부 | EACCES | EACCES |
| 8 | Generation 41, corrected policy | Accepted / 적용 | REPLY | REPLY |

The configured floor was 17. Cold boot 2 accepted 17 after 29. The floor admits valid older policies down to that configured value. 세대 하한은 17이며 29를 적용한 뒤에도 17은 적용됐다. 마지막으로 적용된 세대를 영구 저장하는 롤백 방지는 이 프로필에서 제공하지 않는다.

## Reproduction / 재현

Use a clean public source checkout and the runner from this evidence directory. The public source mapping is `ec637e92ea76f8eb9884fecdd6ac4db0beaabf66`. The measured local commit was `e73dc0e9134d1c9c3981cbfef04fb3ab64ed3cbe`, tree `cb48f9bd7eecb7a423616f91a0a9c46af1330d2f`. Run the following in the Linux native AArch64 build environment with OpenSSL, Python, QEMU, Rust target and cached Cargo dependencies. Use a fresh output directory and the absolute path to the supplied runner.

```sh
src=/path/to/clean/public/checkout
rev=ec637e92ea76f8eb9884fecdd6ac4db0beaabf66
git -C "$src" checkout --detach "$rev"
test "$(git -C "$src" rev-parse HEAD^{tree})" = cb48f9bd7eecb7a423616f91a0a9c46af1330d2f
CARGO_NET_OFFLINE=true python3 /absolute/path/to/independent.py "$src" "$rev" /tmp/jnox494-new-result
```

The runner generates temporary Ed25519 signers. Each reproduction has a new public key and corresponding package and policy hashes. The [receipt](receipt.json) records this run's package, runner, public key, artifact and UART SHA-256 values, the normalized guest decisions, and the app hashes in slot order. 매번 새로운 서명 키를 생성하므로 재현 시 커널·정책 해시는 달라진다. 첨부 JSON에서 이번 실행의 해시와 슬롯별 판정을 확인할 수 있다.
