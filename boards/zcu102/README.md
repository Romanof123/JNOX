# Xilinx ZCU102 Rev 1.0 device tree

The `linux/` directory contains the board source, its Rev B and Rev A ancestors, ZynqMP SoC and clock descriptions, and the binding headers they include. The snapshot comes from Linux v6.12, commit `adc218676eef25575469234709c2d87185ca223a`. The board sources credit Xilinx, Inc. and Michal Simek. Their original notices and the individual binding authors' notices are in the files. [Linux board source](https://github.com/torvalds/linux/blob/adc218676eef25575469234709c2d87185ca223a/arch/arm64/boot/dts/xilinx/zynqmp-zcu102-rev1.0.dts)

The upstream tag object, commit, entry path and SHA-256 of each imported file are recorded in [upstream.json](upstream.json). Linux stores `include/dt-bindings/input/linux-event-codes.h` as a symlink. The snapshot stores the exact bytes of its upstream target, `include/uapi/linux/input-event-codes.h`, at the include path so Windows checkouts can preprocess it.

## Build and inspect

Run from the repository root on Linux or WSL with Python 3.7+, GNU cpp, dtc and fdtget installed. Debian and Ubuntu package dtc and fdtget together as `device-tree-compiler`.

```sh
python3 boards/zcu102/build_dtb.py
```

The offline build verifies the pinned files, preprocesses the entry DTS, compiles it, checks ten properties in the resulting DTB with fdtget and prints its SHA-256. The generated file is `boards/zcu102/build/zynqmp-zcu102-rev1.0.dtb`. Use the same cpp and dtc versions when comparing binary hashes.

| Property | Board declaration |
| --- | --- |
| Console | `serial0:115200n8` resolves to the enabled Cadence UART at `0xff000000`, span `0x1000`. SPI 21 corresponds to GIC INTID 53. |
| GIC | GIC-400 distributor at `0xf9010000`, CPU interface at `0xf9020000`, virtual interface control at `0xf9040000`, virtual CPU interface at `0xf9060000`. |
| Arm architectural timer | Secure physical, non-secure physical, virtual and hypervisor interrupt cells specify PPIs 13, 14, 11 and 10, respectively. The GIC INTIDs are 29, 30, 27 and 26. |

The Linux board file describes physical peripherals and DDR banks. The virtual runner selects its emulated devices, RAM and firmware independently. Boot evidence must identify which DTB the runner passed to the guest.

## Licensing

All files under `linux/` retain their upstream licensing. The five DTS/DTSI files specify `GPL-2.0+`. Binding headers carry their own SPDX expressions, including GPL-2.0-only, the Linux syscall exception, and dual licenses with MIT or BSD-2-Clause. The original Linux COPYING file, relevant license texts and exception are included. [Linux COPYING](linux/COPYING) · [GPL-2.0](linux/LICENSES/preferred/GPL-2.0) · [Linux syscall exception](linux/LICENSES/exceptions/Linux-syscall-note) · [MIT](linux/LICENSES/preferred/MIT) · [BSD-2-Clause](linux/LICENSES/preferred/BSD-2-Clause)
