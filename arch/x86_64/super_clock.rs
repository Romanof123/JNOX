//! Observer and scheduler time for the QEMU PC HPET profile. The independent
//! periodic PIT interrupt supplies wakeups. Missed IRQs do not stop this clock.
use core::ptr::{read_volatile, write_volatile};
use core::sync::atomic::{AtomicU64, Ordering::Relaxed};

const HPET: usize = 0x4000_0000; // supervisor alias for physical 0xfed00000
static PERIOD_FS: AtomicU64 = AtomicU64::new(0);
static ORIGIN: AtomicU64 = AtomicU64::new(0);

fn read(offset: usize) -> u64 {
    unsafe { read_volatile((HPET + offset) as *const u64) }
}

pub(super) fn init() {
    let caps = read(0);
    assert_ne!(caps & (1 << 13), 0, "64-bit HPET required");
    let period = caps >> 32;
    assert!((1..=100_000_000).contains(&period));
    // Enable only the free-running counter; leave the PIT and PIC in control of IRQ0.
    unsafe { write_volatile((HPET + 0x10) as *mut u64, 1) };
    PERIOD_FS.store(period, Relaxed);
    ORIGIN.store(read(0xf0), Relaxed);
}

pub(super) fn now() -> u64 {
    let ticks = read(0xf0).checked_sub(ORIGIN.load(Relaxed)).unwrap();
    ((ticks as u128 * PERIOD_FS.load(Relaxed) as u128) / 1_000_000_000) as u64
}
