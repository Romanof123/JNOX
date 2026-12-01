//! One transaction orders grant ownership, live PTE changes and protected observations.
//! Both pinned PEs enter with IRQs masked. A holder must never await a peer.
use core::sync::atomic::{AtomicU64, Ordering};

static NEXT: AtomicU64 = AtomicU64::new(0);
static SERVING: AtomicU64 = AtomicU64::new(0);
static OWNER: AtomicU64 = AtomicU64::new(0);
const BROKEN: u64 = u64::MAX;

pub(crate) fn is_broken() -> bool {
    OWNER.load(Ordering::Acquire) == BROKEN
}

pub(crate) fn affinity() -> u64 {
    let mpidr: u64;
    unsafe { core::arch::asm!("mrs {}, mpidr_el1", out(reg) mpidr, options(nomem, nostack, preserves_flags)); }
    mpidr & 0xff00_ffffff
}

pub(crate) fn with<R>(body: impl FnOnce() -> R) -> R {
    assert!(super::irq_masked());
    let sctlr: u64;
    unsafe { core::arch::asm!("mrs {}, sctlr_el1", out(reg) sctlr, options(nomem, nostack, preserves_flags)); }
    assert!(sctlr & 1 != 0, "loan transaction before MMU enable");
    let cpu = affinity();
    assert!(cpu < 2);
    if is_broken() { crate::native_el0::cross_loan_fault(); }
    let ticket = NEXT.fetch_add(1, Ordering::Relaxed);
    while SERVING.load(Ordering::Acquire) != ticket {
        if is_broken() { crate::native_el0::cross_loan_fault(); }
        core::hint::spin_loop();
    }
    OWNER.store(cpu + 1, Ordering::Relaxed);
    let result = body();
    OWNER.store(0, Ordering::Relaxed);
    SERVING.store(ticket.wrapping_add(1), Ordering::Release);
    result
}

// A protected service may copy the current grant while already holding the
// transaction. Only PTE validation and the identity-alias copy may nest here.
pub(super) fn aperture_copy<R>(body: impl FnOnce() -> R) -> R {
    if super::irq_masked() && OWNER.load(Ordering::Relaxed) == affinity() + 1 {
        body()
    } else {
        with(body)
    }
}

// Keep queued tickets closed after a partial transition. The pinned fault
// handler wakes CPU0 and never returns to grant state.
pub(crate) fn mapping_fault() -> ! {
    OWNER.store(BROKEN, Ordering::Release);
    crate::native_el0::cross_loan_fault()
}
