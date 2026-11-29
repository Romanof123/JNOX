# Acknowledge X11 writer cleanup / X11 쓰기 권한 정리 확인

CHG-340 · REQ-015/024 · DES-009/013 · VER-015/024. The native three-process package exercises the first dependency of the single-boot Xwayland replacement. Slot 1 initially owns the writer, slot 0 is the declared successor and slot 2 runs the broker. Both applications start as ordinary processes. The five-role resident package keeps its original grants. [Implementation #475](https://github.com/Romanof123/JNOX/issues/475) · [Six-slot design](../resident/replacement.en-ko.md)

The packager requires an initial X11 writer, a distinct routed successor without a tmpfs grant, shared FD support and the broker built with `x11-writer-handoff`. EL1 revokes the primary's grant on exit. A successful SVC 37 token-zero delivery to the broker identifies the dead slot in x3 and, only for this transfer, the successor plus one in x2. Zero in x2 retains its ordinary death meaning. The broker releases the primary’s open file descriptions, staged requests, sockets and any escrows discarded with those sockets. Linked files and unrelated open endpoints retain their lifetimes.

After the socket bank is published and all discarded escrows have been released, the broker calls SVC 204 with x0 = 3, x1 = primary, x2 = successor. A successful acknowledgement grants the successor kernel tmpfs access. The serialized broker applies the same write and bind permissions before its next receive. Repeating the same acknowledgement returns zero while the successor lives. Wrong callers receive EACCES, a mismatched pair receives EINVAL, and an early acknowledgement receives EAGAIN. Losing the successor or broker cancels an outstanding transfer. Process launch and Xauthority access have their own acceptance criteria.

## Acceptance / 검증

The serial AArch64 QEMU run at commit `985e233` passed. Both host policy tests passed. The guest recorded primary 91, successor 92 and broker 0 in one boot. The recovered inode and shared-object checks ran before the successor returned. The audited SHA-256 values are kernel `8baa81ceab8a9a489c5e83a78e2d66a3386e0a1e9705fbefeee430b4abeaf332`, caller `b2af155fe56d2fac692317c012870f936337b3d1d49274cd5195cc10f7d954b4` and broker `57e6c5fc0e8d211fb457131419fbceac844ca0ceb18aff7ea5c5040bcef5918f`. 세 역할 AArch64 게스트에서 주 역할 91, 후속 역할 92, 브로커 0을 확인했고 호스트 정책 시험 2건도 통과했다. [Gate receipt and scope / 시험 증거](https://github.com/Romanof123/JNOX/issues/475#issuecomment-7221795025)

For reproduction from the repository root under the shared serial build/guest lock, set `runtime` to the verified graphics Picolibc output and `out` to a fresh absolute directory. Retain the package manifest, ELF hashes, boot UART, stderr and receipt.

```sh
mkdir "$out"
export CARGO_BUILD_JOBS=1 CARGO_NET_OFFLINE=true CARGO_TARGET_DIR="$out/target"
rustc --edition 2021 --test kernel/src/x11_writer_handoff.rs -o "$out/handoff-policy"
"$out/handoff-policy"
sh sdk/native-aarch64/build-rust.sh --features x11-writer-handoff services/socket/Cargo.toml "$out/broker.elf"
python3 examples/native-xwayland-shm/graphics_dup_gate.py \
    "$runtime" "$out" "$(command -v qemu-system-aarch64)" --tmpfs-x11-handoff
```

The policy tests exercise a premature, mismatched, wrong-role and replayed acknowledgement, alongside broker and successor loss. The guest handshake requires all three exits in the same boot. The successor first observes EACCES from the kernel and broker. It connects to the primary's actual X11 listener, sends a shared FD into the unaccepted stream, closes its own FD and signals that cleanup may start. Primary exit 91 leaves that listener and two file descriptions open. The successor requires EOF on both live connections, ENOENT on a fresh connect, a successful rebind, preserved file data, three more tmpfs inodes and four simultaneous shared backings before exit 92. The broker must exit 0. The capture times out after 60 seconds and records terminal status and SHA-256 identities in `tmpfs-result.json`. This exercise measures resource ownership and has no replacement-frame timing result.

슬롯 1이 종료하면 커널이 기존 쓰기 권한을 회수한다. 슬롯 2 브로커는 인증된 종료 통지에서 후속 슬롯을 받고, 파일 핸들·요청·리스너 및 소켓 큐에서 제거된 공유 FD를 정리한다. 이후에만 SVC 204로 정리 완료를 확인한다. 슬롯 0은 승인 이후 임시 파일 쓰기와 X11 주소 바인딩 권한을 얻는다. 같은 부팅에서 주 역할 91, 후속 역할 92, 브로커 0의 종료값과 커널·ELF 해시를 수집한다. 실제 여섯 슬롯에서 예비 프로세스 기동, Xauthority 부여, Mosaic 재연결 및 화면 복구는 후속 검증 항목이다.
