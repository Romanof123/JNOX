# J-NOX TEE

English · [한국어](README.ko.md)

J-NOX TEE is a Rust firmware payload for Secure EL1 on Arm AArch64. Its first service returns interface version 1.0 to the J-NOX kernel through the EL3 monitor. [J-NOX operating system](https://github.com/Romanof123/JNOX)

**Implementation check.** The standalone payload built with Rust 1.95.0 in WSL. Both host unit tests passed. The ELF entry is `0x20000` and its single read/execute load segment spans `[0x20000,0x21000)`. The parent issue tracks integrated QEMU results and independent acceptance. Physical-board qualification is open.

## First milestone

The bench targets one Cortex-A72 on QEMU `virt-6.2,secure=on`. EL3 forwards the OEM fast SMC64 ID `0xc3004a00` and seven raw scalar operands. The TEE returns `(0,1,0,0)` for seven zero operands and `(-2,0,0,0)` for any other operands. The monitor owns unknown-ID rejection.

Acceptance requires a recorded world transition, exact return values for valid and rejected calls, preservation of unrelated state, and a bounded call path. The plan assigns responsibility for faults and defines what an independent reviewer must observe. [Design and verification plan](docs/design-verification.md) · [J-NOX integration issue #509](https://github.com/Romanof123/JNOX/issues/509)

## Build and test

Use Rust/Cargo 1.95.0, the `aarch64-unknown-none` target, Python 3 and rust-objcopy, llvm-objcopy or aarch64-linux-gnu-objcopy. Run from the repository root.

```sh
cargo test --locked --offline --lib
python3 tools/build.py
```

The host tests exercise every bit of every reserved register individually. The build emits `jnox-tee` (ELF), `jnox-tee.map` and `jnox-tee.bin` under `target/aarch64-unknown-none/release/`. Place the raw image at secure flash offset `0x20000`; the monitor is a separate image. The entry, completion, stack and vector addresses are in the joint contract. [Payload architecture boundary](docs/design-verification.md#payload-architecture-boundary--페이로드-아키텍처-경계)

## Compatibility

The first milestone defines a small, versioned J-NOX interface. Later design reviews may select individual GlobalPlatform Client API and Internal Core API operations or an OP-TEE interoperability profile. Each selected operation will need its own contract and tests. Hardware qualification and any certification assessment require a named product and independent evidence.

## License

You may use this project's original code, examples and documentation under either the [MIT License](LICENSE-MIT) or the [Apache License, Version 2.0](LICENSE-APACHE), at your option (`MIT OR Apache-2.0`), unless a file specifies other terms. Third-party materials retain their own licenses and notices.
