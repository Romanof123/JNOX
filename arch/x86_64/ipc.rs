use super::{Frame, FRAMES, PRIORITIES};
#[cfg(not(x86_user))]
use super::{hex, serial};
use crate::fixed_policy::{Action, Fixed};
use crate::sync_ipc::SyncIpc;
#[cfg(not(x86_user))]
use core::arch::asm;

const CALL: usize = 21;
const RECEIVE: usize = 22;
const REPLY: usize = 23;
// Keep CALL's infinite-wait ABI. Only CALL_UNTIL reads the extra RDX argument.
const CALL_UNTIL: usize = 0x115;

// switch.S saves the general-purpose registers in reverse push order.
pub(super) const RAX: usize = 14;
pub(super) const RDI: usize = 8;
pub(super) const RSI: usize = 9;
const RDX: usize = 11;

// Only task 0 can call endpoint 1. The interrupt gate serializes all access.
static mut CHANNEL: SyncIpc<2> = SyncIpc::new([0b10, 0]);

#[cfg(not(x86_user))]
fn raw_trap(op: usize, mut arg: u64, mut word: u64, deadline: u64) -> (isize, u64, u64) {
    let status: isize;
    unsafe {
        asm!("int 0x32", inlateout("rax") op => status,
             inout("rdi") arg, inout("rsi") word, in("rdx") deadline);
    }
    (status, arg, word)
}

#[cfg(not(any(x86_ipc_faults, x86_ipc_idle, x86_user)))]
fn trap(op: usize, arg: u64, word: u64) -> (u64, u64) {
    let (status, arg, word) = raw_trap(op, arg, word, u64::MAX);
    assert_eq!(status, 0);
    (arg, word)
}

#[cfg(not(x86_user))]
fn report(label: &[u8], word: u64) {
    serial(label);
    hex(word as usize);
    serial(b"\n");
}

#[cfg(not(x86_user))]
fn response(request: u64) -> u64 {
    request.rotate_left(13) ^ 0x1357_9bdf_2468_ace0
}

#[cfg(x86_ipc_faults)]
#[path = "ipc_faults.rs"]
mod faults;

#[cfg(x86_ipc_faults)]
pub(super) fn exchange(id: usize) {
    faults::exchange(id);
}

#[cfg(x86_ipc_idle)]
#[path = "ipc_idle.rs"]
mod idle;

#[cfg(x86_ipc_idle)]
pub(super) fn exchange(id: usize) {
    idle::exchange(id);
}

#[cfg(x86_ipc_idle)]
pub(super) fn both_blocked() -> bool {
    let channel = unsafe { &*(&raw const CHANNEL) };
    channel.blocked(0) && channel.blocked(1)
}

#[cfg(not(any(x86_ipc_faults, x86_ipc_idle, x86_user)))]
pub(super) fn exchange(id: usize) {
    if id == 0 {
        for request in [0x1122_3344, 0xaabb_ccdd_0011_2233] {
            report(b"REQUEST ", request);
            let (reply, _) = trap(CALL, 1, request);
            report(b"RESPONSE ", reply);
            assert_eq!(reply, response(request));
        }
    } else {
        for _ in 0..2 {
            let (token, request) = trap(RECEIVE, 0, 0);
            report(b"RECEIVED ", request);
            trap(REPLY, token, response(request));
        }
    }
}

// Called inside the dispatcher with both contexts saved and interrupts masked.
// A peer completion belongs to a previously blocked task. Write the result
// into its interrupt frame before returning the task to the ready queue.
fn complete(channel: &mut SyncIpc<2>, policy: &mut Fixed, current: Option<usize>) {
    for pid in 0..2 {
        if let Some(done) = channel.take(pid) {
            let registers = unsafe { &mut (*(FRAMES[pid] as *mut Frame)).registers };
            registers[RAX] = done.status as usize;
            registers[RDI] = done.x1 as usize;
            registers[RSI] = done.x2 as usize;
            #[cfg(x86_user)]
            super::user::done(pid, registers[RAX], registers[RDI], registers[RSI]);
            if Some(pid) != current {
                policy.ipc_wake(pid);
                #[cfg(any(x86_ipc_faults, x86_ipc_idle))]
                {
                    serial(b"WAKE ");
                    super::digit(pid);
                    serial(b" STATUS ");
                    hex(done.status as usize);
                    report(b" TICK ", crate::x86_ticks.load(core::sync::atomic::Ordering::Relaxed));
                }
            }
        }
    }
    policy.ipc_priorities(&channel.priorities(PRIORITIES));
}

pub(super) fn timer(policy: &mut Fixed, current: Option<usize>, now: u64) {
    #[cfg(any(x86_ipc_faults, x86_ipc_idle))]
    report(b"PIT TICK ", now);
    let channel = unsafe { &mut *(&raw mut CHANNEL) };
    channel.advance(now);
    complete(channel, policy, current);
}

pub(super) fn handle(policy: &mut Fixed, current: usize, now: u64) -> (Action, &'static [u8]) {
    let channel = unsafe { &mut *(&raw mut CHANNEL) };
    let registers = unsafe { &mut (*(FRAMES[current] as *mut Frame)).registers };
    let arg = registers[RDI];
    let word = registers[RSI] as u64;
    let op = registers[RAX];
    let (result, name): (_, &[u8]) = match op {
        CALL => (channel.call(current, arg, word, u64::MAX, now), b"CALL "),
        CALL_UNTIL => (channel.call(current, arg, word, registers[RDX] as u64, now), b"CALL "),
        RECEIVE => (channel.receive(current, now), b"RECV "),
        REPLY => (channel.reply(current, arg as u64, word, now), b"REPLY "),
        _ => (Err(-38), b"UNKNOWN "),
    };
    registers[RAX] = result.err().unwrap_or(0) as usize;
    registers[RDI] = 0;
    registers[RSI] = 0;
    #[cfg(x86_user)]
    if result.is_err() || op == REPLY {
        super::user::done(current, registers[RAX], 0, 0);
    }
    complete(channel, policy, Some(current));
    let action = if channel.blocked(current) { Action::BlockIpc } else { Action::Poll };
    (action, name)
}

pub(super) fn exit(policy: &mut Fixed, current: usize, now: u64) {
    let channel = unsafe { &mut *(&raw mut CHANNEL) };
    channel.exit(current, now);
    complete(channel, policy, Some(current));
}
