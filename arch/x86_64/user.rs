//! Fixed-image ring-3 integration on a single CPU. Kernel frames stay mapped
//! supervisor-only in every address space, including across CR3 changes.
use super::{digit, hex, initial_frame, ipc, serial, stack_base, Frame, FRAMES, STACK_BYTES};
use crate::{user_arch as arch, x86_ticks};
use crate::fixed_policy::{Action, Fixed};
use core::arch::{asm, global_asm};
use core::sync::atomic::Ordering::Relaxed;

global_asm!(include_str!("user_tasks.S"), fault_case = const cfg!(x86_user_fault) as u8);
unsafe extern "C" {
    static user_client_begin: u8;
    static user_client_end: u8;
    static user_server_begin: u8;
    static user_server_end: u8;
}

unsafe fn image(start: *const u8, end: *const u8) -> &'static [u8] {
    let len = (end as usize).checked_sub(start as usize).unwrap();
    assert!((1..=4096).contains(&len));
    unsafe { core::slice::from_raw_parts(start, len) }
}

pub(super) unsafe fn activate(id: usize) {
    unsafe { arch::activate(id, stack_base(id) + STACK_BYTES) };
}

pub(super) unsafe fn prepare(first: usize) {
    serial(if cfg!(x86_user_fault) { b"USER FAULT\n" } else { b"USER IPC\n" });
    unsafe {
        arch::prepare([image(&raw const user_client_begin, &raw const user_client_end),
                       image(&raw const user_server_begin, &raw const user_server_end)]);
        for id in 0..2 {
            let at = initial_frame(stack_base(id), arch::USER_CODE as *const ());
            let frame = &mut *(at as *mut Frame);
            frame.cs = arch::USER_CS;
            frame.ss = arch::USER_SS;
            frame.rsp = arch::USER_STACK_TOP - 8;
            FRAMES[id] = at;
        }
        activate(first);
    }
}

fn event(prefix: &[u8], pid: usize, fields: &[(&[u8], usize)]) {
    serial(prefix);
    digit(pid);
    for &(label, value) in fields {
        serial(label);
        hex(value);
    }
    serial(b"\n");
}

pub(super) fn validate_entry(id: usize, frame: &Frame) {
    // IF stays clear in this syscall-only profile. Any kernel-mode fault is
    // fatal, not an application outcome. RSP0 is the hardware entry stack.
    assert_eq!((frame.cs, frame.ss), (arch::USER_CS, arch::USER_SS));
    let at = frame as *const Frame as usize;
    let root = arch::active_root();
    let top = arch::rsp0();
    assert_eq!(root, arch::root_pa(id));
    assert_eq!(top, stack_base(id) + STACK_BYTES);
    assert_eq!(at + size_of::<Frame>(), top);
    // The bootstrap frame is 8 bytes below the first hardware frame.
    if unsafe { FRAMES[id] } != at {
        event(b"USER ", id, &[(b" CS ", frame.cs), (b" SS ", frame.ss), (b" CR3 ", root),
              (b" DATA ", arch::data_pa(id)), (b" KBASE ", stack_base(id)),
              (b" RSP0 ", top), (b" FRAME ", at), (b" URSP ", frame.rsp)]);
    }
}

pub(super) fn done(id: usize, status: usize, a: usize, b: usize) {
    event(b"DONE ", id, &[(b" STATUS ", status), (b" A ", a), (b" B ", b)]);
}

pub(super) fn syscall(policy: &mut Fixed, id: usize, ptr: *mut Frame) -> Action {
    // Copy arguments before IPC can modify this frame during completion.
    let (op, a, b) = unsafe {
        let regs = &(*ptr).registers;
        (regs[ipc::RAX], regs[ipc::RDI], regs[ipc::RSI])
    };
    event(b"SYS ", id, &[(b" OP ", op), (b" A ", a), (b" B ", b)]);
    match op {
        0x100 => {
            ipc::exit(policy, id, x86_ticks.load(Relaxed));
            Action::Exit
        }
        0x101 => {
            event(b"CHECK ", id, &[(b" EVENT ", a), (b" VALUE ", b)]);
            unsafe { (*ptr).registers[ipc::RAX] = 0 };
            Action::Poll
        }
        _ => ipc::handle(policy, id, x86_ticks.load(Relaxed)).0,
    }
}

pub(super) fn page_fault(policy: &mut Fixed, id: usize, frame: &Frame) -> Action {
    let error = frame.reason & !(1usize << 63);
    let address: usize;
    unsafe { asm!("mov {}, cr2", out(reg) address, options(nomem, nostack, preserves_flags)) };
    assert_ne!(error & 4, 0); // Only a user fault can retire an application.
    event(b"PF ", id, &[(b" VA ", address), (b" ERROR ", error), (b" RIP ", frame.rip)]);
    ipc::exit(policy, id, x86_ticks.load(Relaxed));
    Action::Exit
}
