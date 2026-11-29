# Installing a signed IPC policy after build / 빌드 후 서명된 IPC 정책 설치

On single-core AArch64 QEMU 6.2.0 `virt`, 13 cold boots used the same kernel and three app ELFs. Replacing only the installed `fw_cfg` sidecar changed which client could call the `echo` service. One additional cold boot rebuilt the conventional static FIFO package from the same three ELFs and confirmed both clients could still call the service. All four Rust verifier cases and nine Python tests passed. [Acceptance #494](https://github.com/Romanof123/JNOX/issues/494) · [Per-boot measurements](observations.json) · [Guest gate](../../verify.py)

| Installed artifact | Policy observed before EL0 | `alpha` → `echo` | `beta` → `echo` |
| --- | --- | --- | --- |
| A, generation 2 | Accepted | Reply from `echo` | `EACCES` |
| B, generation 3 | Accepted | `EACCES` | Reply from `echo` |
| Both callers, generation 4 | Accepted | Reply from `echo` | Reply from `echo` |
| Empty grant set, generation 5 | Accepted | `EACCES` | `EACCES` |
| Absent, too short, too long, damaged signature, different signing key, different app manifest, unknown version, grant outside ceiling, generation 1 | Denied in nine separate boots | `EACCES` | `EACCES` |
| Existing static FIFO package | Conventional static route table | Reply from `echo` | Reply from `echo` |

Both callers attempted one synchronous IPC call to the other client and one to the service on every boot. All client-to-client calls returned `EACCES`. For each granted service call `echo` recorded the kernel-supplied caller slot before the client received and checked its reply. Each denied service call produced a client error and zero matching server receipts. The one policy kernel had SHA-256 `9e994cca82d2736ce179d97142cdf9595f46ab05c94e1abf1e03e5f0cff08b5c`. The gate verified the kernel, manifest and each application digest before and after each boot. The public key was fixed inside this kernel; test signing keys were destroyed before the first boot.

The package's immutable generation floor was 2. A correctly signed generation 1 failed. An older signed artifact at or above 2 remains eligible on a later cold boot because this profile has no trusted writable monotonic state. QEMU provided a read-only boot file named `opt/org.jnox/ipc-policy`; installation on a real board and policy changes while applications are running require separate work.

## Reproduction / 재현

The measured commit `e73dc0e9134d1c9c3981cbfef04fb3ab64ed3cbe` and public checkout `ec637e92ea76f8eb9884fecdd6ac4db0beaabf66` have identical Git tree `cb48f9bd7eecb7a423616f91a0a9c46af1330d2f`. Run in sequence on Linux x86-64 with Python 3.10+, OpenSSL with Ed25519 `pkeyutl -rawin` support, Clang/LLVM, AArch64 system QEMU and the project's Rust toolchain. The verifier and kernel use pinned Cargo locks. On a fresh machine, fetch their dependencies before enabling Cargo offline mode. [Public source tree](https://github.com/Romanof123/JNOX/tree/ec637e92ea76f8eb9884fecdd6ac4db0beaabf66) · [CLI and examples](../../../../docs/deploy-policy-cli.en-ko.md)

```sh
set -eu
git clone https://github.com/Romanof123/JNOX.git jnox-policy-494
cd jnox-policy-494
git fetch origin ec637e92ea76f8eb9884fecdd6ac4db0beaabf66
git checkout --detach FETCH_HEAD
test "$(git rev-parse 'HEAD^{tree}')" = cb48f9bd7eecb7a423616f91a0a9c46af1330d2f
rustup target add --toolchain 1.95.0 aarch64-unknown-none aarch64-unknown-none-softfloat
cargo +1.95.0 fetch --locked --manifest-path kernel/Cargo.toml
cargo +1.95.0 fetch --locked --manifest-path kernel/ipc-policy-verifier/Cargo.toml
run=$(mktemp -d)
export RUSTUP_TOOLCHAIN=1.95.0 CARGO_NET_OFFLINE=true CARGO_BUILD_JOBS=1 CARGO_TARGET_DIR="$run/target"
cargo test --locked --manifest-path kernel/ipc-policy-verifier/Cargo.toml --target x86_64-unknown-linux-gnu -- --test-threads=1
python3 -B tools/test_build_kernel.py
python3 -B tools/test_native_policy_package.py
python3 -B tools/test_service_policy.py
python3 -B verification/deploy-policy/verify.py "$run/result"
```

The first development campaign at local commit `8bec9c6e6896c1b0e0d3cf1ded0b6218105a44a1` passed the host tests, then stopped at the native kernel builder's existing rule excluding every Cargo feature. No guest booted in that campaign. The measured revision admits the optional verifier feature only when the package supplies its trust configuration and reran all tests. Reproduction generates fresh keys; compare immutable hashes across boots in each individual campaign.

## 한국어

같은 커널·앱 3개로 13회 콜드 부팅했다. 커널을 다시 빌드하지 않고 외부 정책 A에서 B로 바꾸자 `alpha`의 서비스 호출 권한이 회수되고 `beta`의 호출이 허용됐다. 허용마다 서버에서 받은 송신 슬롯과 클라이언트가 검증한 실제 응답을 함께 확인했다. 거부된 호출은 `EACCES`를 반환했고 서버에는 전달되지 않았다. 추가로 기존 정적 FIFO 커널을 앱 세 개와 함께 부팅해 양쪽의 서비스 호출이 모두 성공함을 확인했다. 호스트 Rust 4건·Python 9건, 게스트 총 14회가 통과했다.

정상 deny-all 정책과 잘못된 정책은 게스트 호출 결과가 같지만, 부팅 기록에서 정상 세대 승인과 검증 실패를 구분한다. 검증한 최소 세대는 커널에 고정된 2다. 세대 1은 거부되지만 재부팅 간 최신 세대를 보존하는 저장소는 없어서 최소값 이상의 이전 서명 정책을 다시 사용할 수 있다. 이 결과는 QEMU의 부팅 파일 전달과 동기 IPC에 한정된다. 첫 시도에서는 기존 빌드 규칙이 선택한 검증기 기능까지 거부했다. 해당 조건을 수정한 커밋에서 처음부터 다시 검증했다.
