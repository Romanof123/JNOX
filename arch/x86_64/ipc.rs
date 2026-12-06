use super::{hex, serial, Frame, FRAMES};
use crate::fixed_policy::{Action, Fixed};
use crate::sync_ipc::SyncIpc;
use core::arch::asm;

const CALL: usize = 21;
const RECEIVE: usize = 22;
const REPLY: usize = 23;

// switch.S saves these three registers in reverse push order.
const RAX: usize = 14;
const RDI: usize = 8;
const RSI: usize = 9;

// Only task 0 can call endpoint 1. The interrupt gate serializes all access.
static mut CHANNEL: SyncIpc<2> = SyncIpc::new([0b10, 0]);

fn trap(op: usize, mut arg: u64, mut word: u64) -> (u64, u64) {
    let status: isize;
    unsafe {
        asm!("int 0x32", inlateout("rax") op => status,
             inout("rdi") arg, inout("rsi") word);
    }
    assert_eq!(status, 0);
    (arg, word)
}

fn report(label: &[u8], word: u64) {
    serial(label);
    hex(word as usize);
    serial(b"\n");
}

fn response(request: u64) -> u64 {
    request.rotate_left(13) ^ 0x1357_9bdf_2468_ace0
}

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
fn complete(channel: &mut SyncIpc<2>, policy: &mut Fixed, current: usize) {
    for pid in 0..2 {
        if let Some(done) = channel.take(pid) {
            let registers = unsafe { &mut (*(FRAMES[pid] as *mut Frame)).registers };
            registers[RAX] = done.status as usize;
            registers[RDI] = done.x1 as usize;
            registers[RSI] = done.x2 as usize;
            if pid != current {
                policy.ipc_wake(pid);
            }
        }
    }
    policy.ipc_priorities(&channel.priorities([7, 7]));
}

pub(super) fn handle(policy: &mut Fixed, current: usize, now: u64) -> (Action, &'static [u8]) {
    let channel = unsafe { &mut *(&raw mut CHANNEL) };
    let registers = unsafe { &mut (*(FRAMES[current] as *mut Frame)).registers };
    let arg = registers[RDI];
    let word = registers[RSI] as u64;
    let (result, name): (_, &[u8]) = match registers[RAX] {
        CALL => (channel.call(current, arg, word, u64::MAX, now), b"CALL "),
        RECEIVE => (channel.receive(current, now), b"RECV "),
        REPLY => (channel.reply(current, arg as u64, word, now), b"REPLY "),
        _ => (Err(-38), b"UNKNOWN "),
    };
    registers[RAX] = result.err().unwrap_or(0) as usize;
    registers[RDI] = 0;
    registers[RSI] = 0;
    complete(channel, policy, current);
    let action = if channel.blocked(current) { Action::BlockIpc } else { Action::Poll };
    (action, name)
}

pub(super) fn exit(policy: &mut Fixed, current: usize, now: u64) {
    let channel = unsafe { &mut *(&raw mut CHANNEL) };
    channel.exit(current, now);
    complete(channel, policy, current);
}
