//! Historical permit-only bridge for a single pinned producer.
//! CPU0 alone mutates SyncIpc and the local fixed scheduler.
use core::sync::atomic::{AtomicU64, Ordering};
use super::{Fixed, NativeFrame, counter, cross_core, ipc, loans, native_el0_mmu::loan_transaction, safety};

// Only CPU1 writes requests. Only CPU0 takes requests and writes completions.
// A returning CPU1 has acquired its own previous answer before offering another.
// The nonreturning EXIT request is also drained when the CPU0 scheduler joins.
static OFFERED: AtomicU64 = AtomicU64::new(0);
static TAKEN: AtomicU64 = AtomicU64::new(0);
static ANSWERED: AtomicU64 = AtomicU64::new(0);
static REQUEST: [AtomicU64; 4] = [const { AtomicU64::new(0) }; 4];
static ANSWER: [AtomicU64; 3] = [const { AtomicU64::new(0) }; 3];

#[unsafe(no_mangle)]
static mut jnox_permit_safety_event_cpu: [u8; 2048] = [u8::MAX; 2048];
#[unsafe(no_mangle)]
static mut jnox_permit_mapping_event_cpu: [u8; 128] = [u8::MAX; 128];

pub(super) fn note_safety(index: usize) {
    unsafe { (&raw mut jnox_permit_safety_event_cpu[index]).write_volatile(loan_transaction::affinity() as u8); }
}

pub(super) fn note_mapping(index: usize) {
    unsafe { (&raw mut jnox_permit_mapping_event_cpu[index]).write_volatile(loan_transaction::affinity() as u8); }
}

fn offer(op: u64, x: [u64; 3]) -> u64 {
    let previous = OFFERED.load(Ordering::Relaxed);
    assert_eq!(ANSWERED.load(Ordering::Acquire), previous);
    let next = previous.checked_add(1).unwrap_or_else(|| super::fail(9));
    for (dst, word) in REQUEST.iter().zip([op, x[0], x[1], x[2]]) {
        dst.store(word, Ordering::Relaxed);
    }
    OFFERED.store(next, Ordering::Release);
    cross_core::signal(0);
    next
}

pub(super) fn complete(status: i32, x1: u64, x2: u64) {
    let sequence = TAKEN.load(Ordering::Relaxed);
    assert_eq!(ANSWERED.load(Ordering::Relaxed).checked_add(1), Some(sequence));
    for (dst, word) in ANSWER.iter().zip([i64::from(status) as u64, x1, x2]) {
        dst.store(word, Ordering::Relaxed);
    }
    ANSWERED.store(sequence, Ordering::Release);
    cross_core::signal(1);
}

pub(super) fn cpu1_sync(frame: &mut NativeFrame) -> bool {
    assert_eq!(loan_transaction::affinity(), 1);
    let op = frame.x[8];
    match op {
        1 => {
            let status = frame.x[0] as i32;
            cross_core::witness(0, frame);
            offer(op, [frame.x[0], 0, 0]);
            cross_core::exit(status)
        }
        21..=23 => {
            let seq = offer(op, [frame.x[0], frame.x[1], frame.x[2]]);
            cross_core::wait_remote(|| ANSWERED.load(Ordering::Acquire) == seq);
            for (dst, src) in frame.x[..3].iter_mut().zip(&ANSWER) {
                *dst = src.load(Ordering::Relaxed);
            }
        }
        59..=61 => {
            // The original dispatcher enforces the role check. Admission
            // excludes the optional watchdog whose INFO call could drive ENABLE.
            loan_transaction::with(|| safety::service(0, frame));
        }
        _ => return false,
    }
    true
}

/// Called on an actual CPU0 SGI boundary or after the final remote exit join.
/// A local caller's BlockIpc and saved frame are installed before IRQs unmask.
pub(super) fn cpu0_poll(fixed: &mut Fixed) {
    assert_eq!(loan_transaction::affinity(), 0);
    let seq = OFFERED.load(Ordering::Acquire);
    let last = TAKEN.load(Ordering::Relaxed);
    if last == seq { return; }
    assert_eq!(last.checked_add(1), Some(seq));
    TAKEN.store(seq, Ordering::Relaxed);
    let [op, x0, x1, x2] = core::array::from_fn(|i| REQUEST[i].load(Ordering::Relaxed));
    if op == 1 {
        loan_transaction::with(|| {
            safety::exit(0);
            loans::exit_held(0);
        });
        ipc::remote_exit(fixed, counter());
        // CPU1 is terminating. It neither reuses the aperture nor waits for an answer.
        ANSWERED.store(seq, Ordering::Release);
    } else {
        ipc::remote_service(fixed, counter(), op, x0, x1, x2);
    }
}
