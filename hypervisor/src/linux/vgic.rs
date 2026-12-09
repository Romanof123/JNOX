//! One-vCPU GICv2 distributor and virtual timer for QEMU virt.
//! GICV handles guest acknowledge/EOI. Only EL2 accesses GICD, GICC and GICH.
use core::{arch::asm, ptr};
use crate::{hv_halt, line};
use super::devices;

const GICD: usize = 0x0800_0000;
const GICC: usize = 0x0801_0000;
const GICH: usize = 0x0803_0000;
const MAINT: u32 = 25;
const TIMER: u32 = 27;
const UART: u32 = 33;
const LR_PENDING: u32 = 1 << 28;
const LR_ACTIVE: u32 = 1 << 29;
const LR_EOI: u32 = 1 << 19;
const COUNT: usize = 64;

fn read(addr: usize) -> u32 { unsafe { ptr::read_volatile(addr as *const u32) } }
fn write(addr: usize, value: u32) { unsafe { ptr::write_volatile(addr as *mut u32, value) } }
fn sync() { unsafe { asm!("dsb sy", "isb", options(nostack)); } }
fn lr(slot: usize) -> usize { GICH + 0x100 + 4 * slot }
fn bit(id: u32) -> u64 { 1u64 << id }

struct Distributor {
    slots: usize,
    enabled: u64,
    pending: u64,
    active: u64,
    priorities: [u8; COUNT],
    targets: [u8; COUNT],
    config: [u32; 4],
    control: bool,
    timer_enabled: bool,
    timer_claimed: bool,
    tx_level: bool,
    assertions: u64,
    injections: u64,
    completions: u64,
}

static mut DIST: Distributor = Distributor {
    slots: 0, enabled: 0xffff, pending: 0, active: 0, priorities: [0xa0; COUNT],
    targets: [1; COUNT], config: [0xaaaa_aaaa, 0, 0, 0], control: false,
    timer_enabled: false, timer_claimed: false, tx_level: false,
    assertions: 0, injections: 0, completions: 0,
};

// Called at EL2 with IRQ masked on the sole CPU. No reference crosses eret.
fn with_dist<R>(f: impl FnOnce(&mut Distributor) -> R) -> R {
    unsafe { f(&mut *(&raw mut DIST)) }
}

pub fn initialize() {
    write(GICD, 0);
    write(GICC, 0);
    write(GICH, 0);
    let both = (1 << MAINT) | (1 << TIMER);
    write(GICD + 0x180, both);
    write(GICD + 0x80, read(GICD + 0x80) & !both);
    for id in [MAINT, TIMER] {
        unsafe { ptr::write_volatile((GICD + 0x400 + id as usize) as *mut u8, 0x80); }
    }
    write(GICD + 0x280, both);
    with_dist(|d| {
        d.slots = ((read(GICH + 4) & 63) + 1) as usize;
        for i in 0..d.slots { write(lr(i), 0); }
    });
    write(GICH + 8, 0); // VMCR. The guest programs its own PMR and enable.
    write(GICH + 0xf0, 0); // virtual active priority
    write(GICH, 1);
    write(GICD + 0x100, 1 << MAINT);
    write(GICC + 4, 0xff);
    write(GICD, 1);
    write(GICC, 1); // Group 0 as IRQ, combined physical EOI/deactivate
    sync();
}

impl Distributor {
    fn timer_line(&mut self) {
        let enable = self.control && self.enabled & bit(TIMER) != 0 && !self.timer_claimed;
        if enable != self.timer_enabled {
            if enable {
                // A level still asserted will become pending again.
                write(GICD + 0x280, 1 << TIMER);
                write(GICD + 0x100, 1 << TIMER);
            } else {
                write(GICD + 0x180, 1 << TIMER);
            }
            self.timer_enabled = enable;
            sync();
        }
    }

    fn listed(&self, states: u32) -> u64 {
        let mut ids = 0;
        for slot in 0..self.slots {
            let value = read(lr(slot));
            if value & states != 0 { ids |= bit(value & 0x3f); }
        }
        ids
    }

    fn refill(&mut self) {
        self.timer_line();
        if !self.control { return; }
        let sources = self.pending | if self.tx_level { bit(UART) } else { 0 };
        let mut deliver = sources & self.enabled & !self.active
            & !self.listed(LR_PENDING | LR_ACTIVE | LR_EOI);
        for id in 32..COUNT {
            if self.targets[id] & 1 == 0 { deliver &= !bit(id as u32); }
        }
        for slot in 0..self.slots {
            if deliver == 0 { break; }
            if read(lr(slot)) != 0 { continue; }
            let id = deliver.trailing_zeros();
            deliver &= !bit(id);
            let priority = u32::from(self.priorities[id as usize] >> 3) << 23;
            write(lr(slot), id | priority | LR_PENDING | LR_EOI);
            self.pending &= !bit(id);
            if id == TIMER && self.timer_claimed { self.injections += 1; }
        }
        sync();
    }

    fn eoi(&mut self) {
        let mask = u64::from(read(GICH + 0x20)) | (u64::from(read(GICH + 0x24)) << 32);
        for slot in 0..self.slots {
            if mask & (1u64 << slot) == 0 { continue; }
            let completed = read(lr(slot));
            let id = completed & 0x3ff;
            write(lr(slot), 0);
            if id == TIMER && self.timer_claimed {
                self.completions += 1;
                self.timer_claimed = false;
            }
        }
    }

    fn register(&self, offset: usize) -> u32 {
        match offset {
            0x000 => u32::from(self.control),
            0x004 => 1, // 64 interrupt IDs, one CPU, one security state
            0x100..=0x104 | 0x180..=0x184 => half(self.enabled, offset),
            0x200..=0x204 | 0x280..=0x284 => half(self.pending | self.listed(LR_PENDING), offset),
            0x300..=0x304 | 0x380..=0x384 => half(self.active | self.listed(LR_ACTIVE), offset),
            0x400..=0x43c => packed(&self.priorities, offset - 0x400),
            0x800..=0x83c => packed(&self.targets, offset - 0x800),
            0xc00..=0xc0c => self.config[(offset - 0xc00) / 4],
            0xfe8 => 0x20, // GICv2 architecture revision
            _ => 0, // other implemented register fields are RAZ/WI
        }
    }

    fn update(&mut self, offset: usize, value: u32, mask: u32) {
        let bits = u64::from(value) << (8 * (offset & 4));
        match offset {
            0x000 if mask & 1 != 0 => self.control = value & 1 != 0,
            0x100..=0x104 => self.enabled |= bits,
            0x180..=0x184 => self.enabled &= !(bits & !0xffff),
            0x200..=0x204 => self.pending |= bits,
            0x280..=0x284 => {
                let physical_level = if self.timer_claimed { bit(TIMER) } else { 0 };
                self.pending &= !(bits & !physical_level);
            }
            0x300..=0x304 => self.active |= bits,
            0x380..=0x384 => self.active &= !bits,
            0x400..=0x43c => store_packed(&mut self.priorities, offset-0x400, value, mask, 0xf8),
            0x820..=0x83c => store_packed(&mut self.targets, offset-0x800, value, mask, 1),
            0xc08..=0xc0c => {
                let reg = &mut self.config[(offset - 0xc00) / 4];
                *reg = (*reg & !mask) | (value & 0xaaaa_aaaa);
            }
            0xf00 => {
                let filter = value >> 24 & 3;
                if filter == 2 || (filter == 0 && value & (1 << 16) != 0) {
                    self.pending |= bit(value & 15);
                }
            }
            _ => {}
        }
        self.refill();
    }
}

fn half(value: u64, offset: usize) -> u32 { (value >> (8 * (offset & 4))) as u32 }
fn packed(bytes: &[u8; COUNT], i: usize) -> u32 {
    u32::from_le_bytes([bytes[i], bytes[i+1], bytes[i+2], bytes[i+3]])
}
fn store_packed(bytes: &mut [u8; COUNT], i: usize, value: u32, mask: u32, allowed: u8) {
    for (n, byte) in value.to_le_bytes().into_iter().enumerate() {
        if mask & (0xff << (8 * n)) != 0 { bytes[i+n] = byte & allowed; }
    }
}

pub fn distributor(ipa: u64, esr: u64, regs: &mut [u64; 31]) -> bool {
    let Some(offset) = ipa.checked_sub(GICD as u64).filter(|o| *o < 4096) else { return false; };
    let width = 1usize << ((esr >> 22) & 3);
    let offset = offset as usize;
    if esr & (1 << 24) == 0 || esr & ((1<<10) | (1<<8) | (1<<7) | (1<<21)) != 0
        || width > 4 || offset & (width - 1) != 0 { return false; }
    let reg = ((esr >> 16) & 31) as usize;
    let shift = (offset & 3) * 8;
    let mask = u32::MAX >> (32 - 8 * width);
    with_dist(|d| {
        if esr & (1 << 6) != 0 {
            let value = regs.get(reg).copied().unwrap_or(0) as u32 & mask;
            d.update(offset & !3, value << shift, mask << shift);
        } else if let Some(out) = regs.get_mut(reg) {
            *out = u64::from((d.register(offset & !3) >> shift) & mask);
        }
    });
    true
}

pub fn uart_level() {
    let level = devices::tx_irq_asserted();
    with_dist(|d| {
        if level != d.tx_level { d.tx_level = level; d.refill(); }
    });
}

pub fn physical_irq(_regs: &mut [u64; 31]) {
    let ack = read(GICC + 0x0c);
    let id = ack & 0x3ff;
    #[cfg(feature = "control-bench")]
    if id == 26 {
        unsafe { asm!("msr cnthp_ctl_el2, xzr", "isb", options(nostack)) };
        write(GICC + 0x10, ack);
        sync();
        crate::control::preempt(_regs);
        return;
    }
    with_dist(|d| {
        match id {
            MAINT => d.eoi(),
            TIMER if !d.timer_claimed => {
                d.assertions += 1;
                d.timer_claimed = true;
                d.pending |= bit(TIMER);
                d.timer_line(); // mask the physical level until virtual EOI
            }
            1023 => return, // spurious; no interrupt to EOI
            _ => {
                line(b"HOST UNEXPECTED INTID ", u64::from(id));
                unsafe { hv_halt() }
            }
        }
        write(GICC + 0x10, ack);
        sync();
        d.refill();
    });
}

pub fn finish() {
    write(GICD + 0x180, (1 << TIMER) | (1 << MAINT));
    write(GICH, 0);
    sync();
    with_dist(|d| {
        line(b"HOST VTIMER PHYSICAL ", d.assertions);
        line(b"HOST VTIMER INJECTED ", d.injections);
        line(b"HOST VTIMER EOI ", d.completions);
    });
}
