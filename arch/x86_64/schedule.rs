use super::{interrupt_gate, out, serial, start_timer, x86_ticks, x86_trap};
use crate::fixed_policy::{Action, Config, Fixed, Mode};
use core::arch::{asm, global_asm};
use core::mem::size_of;
use core::sync::atomic::{AtomicU64, Ordering::Relaxed};

global_asm!(include_str!("switch.S"), ipc = const cfg!(jnox_native_sync_ipc) as u8);

#[cfg(jnox_native_sync_ipc)]
#[path = "ipc.rs"]
mod ipc;

const STACK_BYTES: usize = 16384;
const PRIORITIES: [u8; 2] = if cfg!(x86_ipc_faults) { [8, 7] } else { [7, 7] };

#[repr(align(16384))]
struct Stack([u8; STACK_BYTES]);

// In switch.S the software-saved registers and reason precede the CPU frame.
#[repr(C)]
struct Frame {
    registers: [usize; 15],
    reason: usize,
    rip: usize,
    cs: usize,
    flags: usize,
    rsp: usize,
    ss: usize,
}

static mut STACKS: [Stack; 2] = [const { Stack([0; STACK_BYTES]) }; 2];
// One CPU. Only run() and interrupt gates access these, with IF clear.
static mut FRAMES: [usize; 2] = [0; 2];
static mut POLICY: Option<Fixed> = None;
static INTERRUPTS: [AtomicU64; 2] = [const { AtomicU64::new(0) }; 2];

unsafe extern "C" {
    fn x86_timer_gate();
    fn x86_yield_gate();
    fn x86_exit_gate();
    fn x86_enter(frame: usize) -> !;
    #[cfg(not(jnox_native_sync_ipc))]
    fn x86_wait_tick(counter: *const u64, cookie: u64) -> u64;
    #[cfg(jnox_native_sync_ipc)]
    fn x86_ipc_gate();
}

pub(super) unsafe fn install_gates(base: *mut u128) {
    unsafe {
        for (vector, entry) in [(32, x86_timer_gate as *const ()), (48, x86_yield_gate as *const ()),
                                 (49, x86_exit_gate as *const ())] {
            base.add(vector).write(interrupt_gate(entry));
        }
        #[cfg(jnox_native_sync_ipc)]
        base.add(0x32).write(interrupt_gate(x86_ipc_gate as *const ()));
    }
}

fn stack_base(id: usize) -> usize {
    assert!(id < 2);
    unsafe { (&raw mut STACKS[id].0).cast::<u8>() as usize }
}

pub(super) fn run() -> ! {
    let mode = if cfg!(x86_schedule = "fifo") {
        serial(b"POLICY FIFO\n");
        Mode::Fifo
    } else {
        serial(b"POLICY RR\n");
        Mode::RoundRobin(1)
    };
    let tasks = PRIORITIES.map(|priority| Config { priority, delay: 0 });
    let policy = Fixed::new(&tasks, mode, 0).unwrap();
    let first = policy.current().unwrap();
    #[cfg(jnox_native_sync_ipc)]
    serial(if cfg!(x86_ipc_faults) { b"IPC FAULTS\n" } else { b"IPC SYNC\n" });
    unsafe {
        for (id, entry) in [task::<0> as *const (), task::<1> as *const ()].into_iter().enumerate() {
            // Enter an extern "C" function with SysV call-entry alignment.
            let rsp = stack_base(id) + STACK_BYTES - 8;
            let frame = (rsp - size_of::<Frame>()) as *mut Frame;
            frame.write(Frame { registers: [0; 15], reason: 0, rip: entry as usize,
                                cs: 8, flags: 2, rsp, ss: 16 });
            FRAMES[id] = frame as usize;
        }
        POLICY = Some(policy);
        start_timer();
        x86_enter(FRAMES[first])
    }
}

fn digit(id: usize) {
    serial(&[b'0' + id as u8]);
}

fn hex(value: usize) {
    let mut buf = [0; 16];
    for (i, ch) in buf.iter_mut().enumerate() {
        *ch = b"0123456789abcdef"[(value >> (60 - i * 4)) & 15];
    }
    serial(&buf);
}

extern "C" fn task<const ID: usize>() -> ! {
    let cookie = 0x7654_3210_1234_5678_u64 ^ ID as u64;
    let mut local = 0;
    let ptr = &raw mut local;
    unsafe { ptr.write_volatile(cookie) };
    let addr = ptr as usize;
    assert!((stack_base(ID)..stack_base(ID) + STACK_BYTES).contains(&addr));
    serial(b"ENTER ");
    digit(ID);
    serial(b" LOCAL ");
    hex(addr);
    serial(b"\n");

    #[cfg(jnox_native_sync_ipc)]
    ipc::exchange(ID);
    #[cfg(not(jnox_native_sync_ipc))]
    timer_work::<ID>(cookie);
    assert_eq!(unsafe { ptr.read_volatile() }, cookie);
    #[cfg(not(jnox_native_sync_ipc))]
    {
        serial(b"RESUMED ");
        digit(ID);
        serial(b"\n");
    }
    unsafe { asm!("int 0x31", options(noreturn)) }
}

#[cfg(not(jnox_native_sync_ipc))]
fn timer_work<const ID: usize>(cookie: u64) {
    let wait = || unsafe { assert_eq!(x86_wait_tick(INTERRUPTS[ID].as_ptr(), cookie), 1) };
    wait();
    if cfg!(x86_schedule = "fifo") && ID == 0 {
        wait();
        unsafe { asm!("int 0x30") };
    }
}

#[unsafe(no_mangle)]
unsafe extern "C" fn x86_dispatch(frame: *mut Frame) -> usize {
    // No reference to policy or stack memory crosses the assembly restore.
    let policy = unsafe { (*(&raw mut POLICY)).as_mut().unwrap() };
    let old = policy.current().unwrap();
    let base = stack_base(old);
    let at = frame as usize;
    assert!((base..=base + STACK_BYTES - size_of::<Frame>()).contains(&at));
    assert!((base..base + STACK_BYTES).contains(&unsafe { (*frame).rsp }));
    unsafe { FRAMES[old] = at };
    let (action, name): (_, &[u8]) = match unsafe { (*frame).reason } {
        0 => {
            out(0x20, 0x20);
            x86_ticks.fetch_add(1, Relaxed);
            INTERRUPTS[old].fetch_add(1, Relaxed);
            #[cfg(jnox_native_sync_ipc)]
            ipc::timer(policy, old, x86_ticks.load(Relaxed));
            (Action::Poll, b"IRQ ")
        }
        1 => (Action::Yield, b"YIELD "),
        2 => {
            #[cfg(jnox_native_sync_ipc)]
            ipc::exit(policy, old, x86_ticks.load(Relaxed));
            (Action::Exit, b"EXIT ")
        }
        #[cfg(jnox_native_sync_ipc)]
        3 => ipc::handle(policy, old, x86_ticks.load(Relaxed)),
        _ => panic!(),
    };
    assert_eq!(policy.event(x86_ticks.load(Relaxed), action), Some(true));
    serial(name);
    digit(old);
    serial(b" ");
    if let Some(next) = policy.current() {
        digit(next);
        serial(b"\n");
        return unsafe { FRAMES[next] };
    }
    assert!(policy.finished());
    serial(b"END\nJNOX x86_64 READY\n");
    out(0xf4, 0x10);
    unsafe { x86_trap() }
}
