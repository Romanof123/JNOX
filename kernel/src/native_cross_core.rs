//! PID0 is owned exclusively by CPU1. CPU0 owns the fixed scheduler and both
//! local PIDs. Apart from loans, the two sides exchange only published scalars.
use super::{arm_compare, clock_gettime, context, counter, decimal, loans, native_el0_enter,
            native_el0_mmu, native_sleep_switch, sleep_until, uart_write, unsigned,
            NativeFrame, COUNT, EXIT_STATUS, INITIAL_PSTATE};
use core::arch::{asm, global_asm};
use core::sync::atomic::{AtomicU64, Ordering};

const SGI: u32 = 1;
// This flag alone is exchanged with both PEs untranslated. CPU0 never reads
// it after publishing. All remaining handshakes happen with translation on.
static TABLES_READY: AtomicU64 = AtomicU64::new(0);
static ATTACHED: AtomicU64 = AtomicU64::new(0);
static START: AtomicU64 = AtomicU64::new(0);
static ENTRY: AtomicU64 = AtomicU64::new(0);
static USER_SP: AtomicU64 = AtomicU64::new(0);
static STOPPED: AtomicU64 = AtomicU64::new(0);
static STATUS: AtomicU64 = AtomicU64::new(0);
static FAULT: AtomicU64 = AtomicU64::new(0);

static mut IDLE: context::Stack = context::Stack([0; context::STACK_BYTES]);
static mut PPI_COUNT: u64 = 0; // CPU1 only until terminal release.
const OPS: [u64; 7] = [1, 6, 7, 33, 34, 35, 36];
const WIDTH: usize = 8;
static mut TRAPS: [[[u64; WIDTH]; OPS.len()]; COUNT] = [[[0; WIDTH]; OPS.len()]; COUNT];

global_asm!(".section .text.native_cross_terminal,\"ax\"",
            ".global jnox_native_cross_terminal", "jnox_native_cross_terminal:",
            "wfe", "b jnox_native_cross_terminal");
unsafe extern "C" { fn jnox_native_cross_terminal() -> !; }

pub(super) fn cpu() -> usize {
    let id: u64;
    unsafe { asm!("mrs {}, mpidr_el1", out(reg) id, options(nomem, nostack, preserves_flags)); }
    (id & 0xff) as usize
}

fn send_event() {
    unsafe { asm!("dsb sy", "sev", options(nostack, preserves_flags)); }
}

pub(super) fn signal(target: usize) {
    unsafe { asm!("dsb ishst", options(nostack, preserves_flags)); }
    context::gic_write(context::GICD + 0xf00, (1u32 << (16 + target)) | SGI);
    send_event();
}

pub(super) fn wait_remote(ready: impl Fn() -> bool) {
    while !ready() {
        unsafe { asm!("wfe", options(nomem, nostack, preserves_flags)); }
    }
}

pub(crate) fn publish_tables() {
    TABLES_READY.store(1, Ordering::Release);
    send_event();
}

// Configure banked GIC distributor registers and this PE's CPU interface.
// CPU0 has already configured and enabled the shared distributor.
fn configure_local() {
    let bits = (1 << context::TIMER_IRQ) | (1 << SGI);
    context::gic_write(context::GICD + 0x80, context::gic_read(context::GICD + 0x80) & !bits);
    for id in [SGI, context::TIMER_IRQ] {
        unsafe { core::ptr::write_volatile((context::GICD + 0x400 + id as usize) as *mut u8, 0x80); }
    }
    context::gic_write(context::GICD + 0x280, 1 << context::TIMER_IRQ);
    context::gic_write(context::GICD + 0x100, bits);
    context::gic_write(context::GICC + 4, 0xff);
    context::gic_write(context::GICC, 1);
    unsafe { asm!("dsb sy", "isb", options(nostack, preserves_flags)); }
}

#[unsafe(no_mangle)]
extern "C" fn jnox_native_cross_secondary() -> ! {
    wait_remote(|| TABLES_READY.load(Ordering::Acquire) == 1);
    let ctl: u64;
    unsafe { asm!("mrs {}, sctlr_el1", out(reg) ctl, options(nomem, nostack, preserves_flags)); }
    if ctl & (0x1005 | (3 << 24)) != 0 { unsafe { jnox_native_cross_terminal() } }
    unsafe { native_el0_mmu::activate_cold_root(ctl); }
    arm_compare(None);
    configure_local();
    if cpu() != 1 || native_el0_mmu::active() != Some(0) { fault(1); }
    ATTACHED.store(1, Ordering::Release);
    send_event();
    wait_remote(|| START.load(Ordering::Acquire) == 1);
    unsafe { native_el0_enter(ENTRY.load(Ordering::Relaxed), USER_SP.load(Ordering::Relaxed),
                              INITIAL_PSTATE, 0) }
}

pub(super) fn launch(entry: u64, sp: u64, hz: u64) {
    let start = counter();
    while ATTACHED.load(Ordering::Acquire) != 1 {
        if counter().wrapping_sub(start) >= hz / 2 { super::fail(30); }
        core::hint::spin_loop();
    }
    configure_local();
    uart_write(b"NATIVE CROSS READY cpu0=1,2 cpu1=0\n");
    ENTRY.store(entry, Ordering::Relaxed);
    USER_SP.store(sp, Ordering::Relaxed);
    START.store(1, Ordering::Release);
    send_event();
}

pub(super) fn fault(code: u64) -> ! {
    FAULT.store(code, Ordering::Release);
    signal(0);
    unsafe { jnox_native_cross_terminal() }
}

pub(super) fn check_fault() {
    if native_el0_mmu::loan_transaction::is_broken() { super::cross_loan_fault(); }
    let code = FAULT.load(Ordering::Acquire);
    if code != 0 {
        super::safety::force_terminal_low();
        uart_write(b"NATIVE CROSS CPU1 FAULT ");
        unsigned(code);
        uart_write(b"\n");
        super::fail(31);
    }
}

pub(super) fn exit(status: i32) -> ! {
    arm_compare(None);
    STATUS.store(status as u64, Ordering::Relaxed);
    STOPPED.store(1, Ordering::Release);
    signal(0);
    unsafe { jnox_native_cross_terminal() }
}

// Rows are disjoint by PID. Consume after the CPU1 terminal acquire. Record
// the first successful service, including the actual trap frame VA and TTBR.
pub(super) fn witness(pid: usize, f: &NativeFrame) {
    let Some(op) = OPS.iter().position(|&x| x == f.x[8]) else { return; };
    if f.x[8] != 1 && f.x[0] != 0 { return; }
    let core = cpu();
    if (pid == 0 && core != 1) || (pid != 0 && core != 0) || native_el0_mmu::active() != Some(pid) {
        if core == 1 { fault(2); } else { super::fail(32); }
    }
    unsafe {
        let row = (&raw mut TRAPS).cast::<[u64; WIDTH]>().add(pid * OPS.len() + op);
        if (*row)[0] != 0 { return; }
        let ttbr: u64;
        asm!("mrs {}, ttbr0_el1", out(reg) ttbr, options(nomem, nostack, preserves_flags));
        row.write([f.x[8], core as u64, pid as u64, f.elr, f.sp_el0,
                   f as *const NativeFrame as u64, ttbr, f.x[0]]);
    }
}

pub(super) fn syscall(f: &mut NativeFrame) {
    let now = counter();
    match f.x[8] {
        1 => {
            witness(0, f);
            loans::exit(0);
            exit(f.x[0] as i32);
        }
        6 => f.x[0] = clock_gettime(f.x[0], f.x[1] as usize, now) as u64,
        7 => match sleep_until(f) {
            Ok(target) if target.saturating_sub(now) > i64::MAX as u64 => f.x[0] = (-75i64) as u64,
            Ok(target) => {
                if target > now {
                    arm_compare(Some(target));
                    let top = (&raw mut IDLE).cast::<u8>().wrapping_add(context::STACK_BYTES);
                    unsafe { native_sleep_switch(top); }
                }
                f.x[0] = 0;
            }
            Err(code) => f.x[0] = code as u64,
        },
        8 => f.x[0] = 0,
        9..=19 => f.x[0] = (-95i64) as u64,
        33..=36 => loans::service(0, f),
        _ => f.x[0] = (-38i64) as u64,
    }
    witness(0, f);
}

pub(super) fn secondary_irq(iar: u32, frame: *mut NativeFrame) -> u64 {
    let id = iar & 0x3ff;
    if id >= 1020 { return 0; }
    let wake = id == context::TIMER_IRQ;
    if wake {
        if !frame.is_null() { fault(3); } // Only a blocked PID0 arms the physical compare.
        arm_compare(None);
        unsafe { PPI_COUNT += 1; }
    }
    eoi(iar);
    u64::from(wake)
}

pub(super) fn is_signal(iar: u32) -> bool { iar & 0x3ff == SGI }

pub(super) fn eoi(iar: u32) {
    unsafe { asm!("dsb sy", options(nostack, preserves_flags)); }
    context::gic_write(context::GICC + 0x10, iar);
    unsafe { asm!("dsb sy", options(nostack, preserves_flags)); }
}

pub(super) fn join() {
    wait_remote(|| STOPPED.load(Ordering::Acquire) == 1 || FAULT.load(Ordering::Acquire) != 0);
    check_fault();
    let status = STATUS.load(Ordering::Relaxed) as i32;
    unsafe { EXIT_STATUS[0] = status; }
    for task in unsafe { TRAPS } {
        for row in task.into_iter().filter(|row| row[0] != 0) {
            uart_write(b"NATIVE CROSS TRAP");
            for n in row { uart_write(b" "); unsigned(n); }
            uart_write(b"\n");
        }
    }
    uart_write(b"NATIVE CROSS CPU1 PPI30 ");
    unsigned(unsafe { PPI_COUNT });
    uart_write(b" EXIT ");
    decimal(status as i64);
    uart_write(b"\n");
}
