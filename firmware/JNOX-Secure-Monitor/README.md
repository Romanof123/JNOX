# J-NOX Secure Monitor

English · [한국어](README.ko.md)

J-NOX Secure Monitor is a Rust and AArch64 assembly runtime at EL3. It lets the non-secure J-NOX kernel ask the J-NOX Trusted Execution Environment (TEE) at Secure EL1 for its interface version, then resumes the caller with four public result registers. The firmware in this repository targets a single-core QEMU fixture. Independent integration and board evidence are tracked separately.

| Component | Responsibility in the single-core fixture |
| --- | --- |
| QEMU and the host harness | Map the combined monitor and TEE flash at reset, place the kernel ELF in normal RAM and start CPU 0 at the EL3 reset vector. |
| J-NOX Secure Monitor at EL3 | Check the call against a fixed policy, preserve each world's CPU context and route the result to the original caller. This is the BL31-style runtime role. |
| [J-NOX TEE](https://github.com/Romanof123/JNOX-TEE) at Secure EL1 | Own the service and report its version. A test payload can stand in during bring-up. |
| J-NOX in the non-secure world | Issue the call and consume the result. A test caller can stand in during bring-up. |

The target is QEMU `virt-6.2,secure=on,virtualization=off,gic-version=2` with a Cortex-A72, one CPU and 128 MiB of normal RAM. The fixture assigns OEM fast SMC64 ID `0xc3004a00` to VERSION. The non-secure kernel derives no general OEM namespace ownership from this private allocation. Board-level isolation and timing require measurements on a selected board.

## Build

With the Rust `aarch64-unknown-none` standard library installed, run these commands from the repository root.

```sh
cargo test --lib
cargo build --release --target aarch64-unknown-none --bin jnox-monitor
llvm-objcopy -O binary target/aarch64-unknown-none/release/jnox-monitor monitor.bin
```

The ELF provides symbols for the host debugger. Place the raw monitor at flash offset zero and the separately linked TEE binary at offset `0x20000`. The kernel must enter at `0x40200000`. The build, boot and exception contracts are documented in the [firmware implementation notes](docs/firmware.md).

The plan gives each obligation an ID, an independent check and an evidence requirement. Start with M-04 for the version transaction and M-05 for rejection without a world switch. The parent kernel tracks integration of the three images in issue #509. [Bilingual design and verification plan](docs/design-and-verification.md) · [J-NOX kernel integration gate](https://github.com/Romanof123/JNOX/issues/509)

For upstream context, TF-A documents a wider boot chain that includes its BL31 EL3 runtime. Rusted Firmware-A (RF-A) is an upstream Rust implementation of the BL31 role for Armv9-A and later systems. These projects provide architectural references. [TF-A firmware design](https://tf-a.docs.trustedfirmware.org/en/stable/design/firmware-design.html) · [RF-A project overview](https://www.trustedfirmware.org/blog/rf-a-v020blog/) · [QEMU virt machine](https://www.qemu.org/docs/master/system/arm/virt.html)

## License

You may use this project's original code, examples and documentation under either the [MIT License](LICENSE-MIT) or the [Apache License, Version 2.0](LICENSE-APACHE), at your option (`MIT OR Apache-2.0`), unless a file specifies other terms. Third-party materials retain their own licenses and notices.
