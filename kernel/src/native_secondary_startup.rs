//! CPU0 checks the secondary while both PEs have translation and data caching off.
//! Only CPU0 writes UART. The pinned native profile releases the secondary separately.
use super::{counter, decimal, unsigned};
use crate::{park, uart_write};
use core::arch::{asm, global_asm};
use core::sync::atomic::{AtomicU64, Ordering};

// Each field has one writer, CPU1. CPU0 initialized BSS before the PSCI call.
// The release cookie publishes the other fields before CPU1 parks or waits for page tables.
static MPIDR: AtomicU64 = AtomicU64::new(0);
static FREQUENCY: AtomicU64 = AtomicU64::new(0);
static SCTLR: AtomicU64 = AtomicU64::new(0);
static LEVEL: AtomicU64 = AtomicU64::new(0);
static ENTRY_SP: AtomicU64 = AtomicU64::new(0);
static LIVE_SP: AtomicU64 = AtomicU64::new(0);
static ACK: AtomicU64 = AtomicU64::new(0);

const STACK_BYTES: usize = if cfg!(jnox_native_cross_core) { 16 * 1024 } else { 4096 };
global_asm!(include_str!("../../arch/aarch64/native_secondary_startup.S"),
            report = sym secondary, ack = sym ACK, stack_bytes = const STACK_BYTES,
            cross_core = const cfg!(jnox_native_cross_core) as usize);

unsafe extern "C" {
    fn jnox_native_secondary_entry();
    fn jnox_native_secondary_publish(cookie: u64) -> !;
    static jnox_native_secondary_stack_bottom: u8;
    static jnox_native_secondary_stack_top: u8;
    static __bss_end: u8;
    static __stack_top: u8;
}

struct State { mpidr: u64, hz: u64, sctlr: u64, el: u64, sp: u64 }

#[inline(always)]
fn state() -> State {
    let (mpidr, hz, sctlr, el, sp): (u64, u64, u64, u64, u64);
    unsafe {
        asm!("mrs {mpidr}, mpidr_el1", "mrs {hz}, cntfrq_el0", "mrs {sctlr}, sctlr_el1",
             "mrs {el}, CurrentEL", "mov {sp}, sp",
             mpidr = out(reg) mpidr, hz = out(reg) hz, sctlr = out(reg) sctlr,
             el = out(reg) el, sp = out(reg) sp, options(nomem, nostack, preserves_flags));
    }
    State { mpidr, hz, sctlr, el: el >> 2, sp }
}

extern "C" fn secondary(cookie: u64, entry_sp: u64) -> ! {
    let cpu = state();
    MPIDR.store(cpu.mpidr, Ordering::Relaxed);
    FREQUENCY.store(cpu.hz, Ordering::Relaxed);
    SCTLR.store(cpu.sctlr, Ordering::Relaxed);
    LEVEL.store(cpu.el, Ordering::Relaxed);
    ENTRY_SP.store(entry_sp, Ordering::Relaxed);
    LIVE_SP.store(cpu.sp, Ordering::Relaxed);
    unsafe { jnox_native_secondary_publish(cookie) }
}

fn field(label: &[u8], value: u64) {
    uart_write(label);
    unsigned(value);
}

fn row(label: &[u8], cpu: &State) {
    uart_write(label);
    field(b" mpidr=", cpu.mpidr);
    field(b" hz=", cpu.hz);
    field(b" el=", cpu.el);
    field(b" sctlr=", cpu.sctlr);
    field(b" sp=", cpu.sp);
}

fn fail(reason: &[u8]) -> ! {
    uart_write(b"NATIVE SECONDARY FAIL ");
    uart_write(reason);
    uart_write(b"\n");
    park()
}

pub(super) fn check() {
    let primary = state();
    let bottom = (&raw const jnox_native_secondary_stack_bottom) as u64;
    let top = (&raw const jnox_native_secondary_stack_top) as u64;
    let primary_limit = (&raw const __bss_end) as u64;
    let primary_top = (&raw const __stack_top) as u64;
    // A nonzero correlation cookie for this startup. Counted boots can repeat it.
    let cookie = (counter().rotate_left(17) ^ 0x4a4e_4f58_0518_0000) | 1;
    row(b"NATIVE SECONDARY BOOT", &primary);
    field(b" cookie=", cookie);
    uart_write(b" conduit=hvc\n");
    const AFFINITY: u64 = 0xff00ffffff;
    if primary.mpidr & AFFINITY != 0 || primary.el != 1 || primary.sctlr & 5 != 0
        || primary.hz == 0 || primary.sp <= primary_limit || primary.sp > primary_top
        || top > primary_limit || top - bottom != STACK_BYTES as u64 || ACK.load(Ordering::Relaxed) != 0 {
        fail(b"PRIMARY");
    }
    let mut status = 0xc400_0003u64; // PSCI CPU_ON, SMC64 calling convention, HVC conduit.
    unsafe {
        asm!("dsb sy", "hvc #0", inout("x0") status, inout("x1") 1u64 => _,
             inout("x2") jnox_native_secondary_entry as *const () as u64 => _,
             inout("x3") cookie => _, clobber_abi("C"), options(nostack));
    }
    if status != 0 {
        uart_write(b"NATIVE SECONDARY FAIL PSCI ");
        decimal(status as i64);
        uart_write(b"\n");
        park();
    }
    let started = counter();
    while ACK.load(Ordering::Acquire) != cookie {
        if counter().wrapping_sub(started) >= primary.hz / 2 { fail(b"TIMEOUT"); }
        core::hint::spin_loop();
    }
    let other = State {
        mpidr: MPIDR.load(Ordering::Relaxed), hz: FREQUENCY.load(Ordering::Relaxed),
        sctlr: SCTLR.load(Ordering::Relaxed), el: LEVEL.load(Ordering::Relaxed),
        sp: LIVE_SP.load(Ordering::Relaxed),
    };
    let entry_sp = ENTRY_SP.load(Ordering::Relaxed);
    row(b"NATIVE SECONDARY ACK", &other);
    field(b" entry_sp=", entry_sp);
    field(b" stack_bottom=", bottom);
    field(b" stack_top=", top);
    field(b" cookie=", ACK.load(Ordering::Relaxed));
    uart_write(b"\n");
    if other.mpidr & AFFINITY != 1 || other.hz != primary.hz || other.el != 1
        || other.sctlr & 5 != 0 || entry_sp != top || other.sp <= bottom
        || other.sp > top || other.sp & 15 != 0 {
        fail(b"SECONDARY");
    }
    #[cfg(not(jnox_native_cross_core))]
    uart_write(b"NATIVE SECONDARY READY psci=0 workload_cpu=0\n");
    #[cfg(jnox_native_cross_core)]
    uart_write(b"NATIVE SECONDARY ACKED psci=0\n");
}
