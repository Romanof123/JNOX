//! QEMU virt EL1 fw_cfg PIO access. Callers serialize selector and stream reads.
use crate::native_el0_mmu::FW_CFG;

pub(super) fn fw_select(selector: u16) {
    unsafe { ((FW_CFG + 8) as *mut u16).write_volatile(selector.to_be()) }
}

pub(super) fn fw_bytes<const N: usize>() -> [u8; N] {
    core::array::from_fn(|_| unsafe { (FW_CFG as *const u8).read_volatile() })
}
