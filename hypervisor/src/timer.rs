//! Host-owned non-secure EL2 physical timer on the single-CPU virt GICv2.
use core::{arch::asm, ptr};
use crate::{image::Image, stage2};

const GICD: usize = 0x0800_0000;
const GICC: usize = 0x0801_0000;
pub const INTID: u32 = 26;
const MASK: u32 = 1 << INTID;
const TICKS_PER_SECOND: u64 = 50;
pub const MAX_TICKS: u32 = 100;

unsafe fn write(address: usize, value: u32) {
    unsafe { ptr::write_volatile(address as *mut u32, value) }
}

unsafe fn read(address: usize) -> u32 {
    unsafe { ptr::read_volatile(address as *const u32) }
}

pub unsafe fn initialize() {
    // EL2 exclusively owns the physical GIC. The guest's GIC registers
    // translate to private RAM pages and cannot alter the host interrupt.
    unsafe {
        asm!("msr cnthp_ctl_el2, xzr", "isb", options(nostack));
        write(GICC, 0);
        write(GICD, 0);
        write(GICD + 0x80, read(GICD + 0x80) & !MASK);
        ptr::write_volatile((GICD + 0x400 + INTID as usize) as *mut u8, 0x80);
        write(GICD + 0x280, MASK);
        write(GICD + 0x100, MASK);
        write(GICC + 4, 0xff);
        write(GICD, 1);
        write(GICC, 1);
        asm!("dsb sy", "isb", options(nostack));
    }
}

pub unsafe fn arm() {
    let freq: u64;
    unsafe {
        asm!("mrs {}, cntfrq_el0", out(reg) freq, options(nostack));
        let interval = (freq / TICKS_PER_SECOND).max(1);
        asm!("msr cnthp_tval_el2, {}", "msr cnthp_ctl_el2, {}", "isb",
            in(reg) interval, in(reg) 1u64, options(nostack));
    }
}

pub unsafe fn acknowledge() -> u32 {
    unsafe {
        let ack = read(GICC + 0x0c);
        let id = ack & 0x3ff;
        if id == INTID {
            asm!("msr cnthp_ctl_el2, xzr", "isb", options(nostack));
            write(GICC + 0x10, ack);
            asm!("dsb sy", options(nostack));
        }
        id
    }
}

// The stock image identity-maps its kernel text. Check both its saved ELF
// bytes and live bytes reached through the guest's current translation.
// This avoids treating any EL1 idle wait or an arbitrary address as park.
unsafe fn instruction_matches(image: &Image<'_>, va: usize, opcode: u32) -> bool {
    if image.executable_word(va) != Some(opcode) {
        return false;
    }
    let saved: u64;
    let result: u64;
    unsafe {
        asm!("mrs {saved}, par_el1", "at s12e1r, {va}", "isb",
            "mrs {result}, par_el1", "msr par_el1, {saved}",
            saved=out(reg) saved, result=out(reg) result, va=in(reg) va, options(nostack));
    }
    let _ = saved;
    let pa = ((result as usize) & 0x0000_ffff_ffff_f000) | (va & 0xfff);
    if result & 1 != 0 || pa != stage2::RAM_PA + (va - stage2::IPA_START) {
        return false;
    }
    unsafe { ptr::read_volatile(pa as *const u32) == opcode }
}

pub unsafe fn at_park(image: &Image<'_>, pc: usize) -> bool {
    if pc & 3 != 0 || !(stage2::IPA_START..stage2::IPA_START + stage2::RAM_BYTES).contains(&pc) {
        return false;
    }
    const WFE: u32 = 0xd503_205f;
    const BRANCH_BACK_ONE: u32 = 0x17ff_ffff;
    for first in [pc, pc - 4] {
        if unsafe { instruction_matches(image, first, WFE)
            && instruction_matches(image, first + 4, BRANCH_BACK_ONE) } {
            return true;
        }
    }
    false
}
