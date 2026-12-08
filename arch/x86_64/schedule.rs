use super::{interrupt_gate, serial};
#[cfg(not(x86_native_apps))]
use super::{out, start_timer, x86_ticks, x86_trap};
#[cfg(not(x86_native_apps))]
use crate::fixed_policy::{Action, Config, Fixed, Mode};
use core::arch::global_asm;
#[cfg(not(x86_user))]
use core::arch::asm;
use core::mem::size_of;
#[cfg(not(x86_native_apps))]
use core::sync::atomic::{AtomicU64, Ordering::Relaxed};

global_asm!(include_str!("switch.S"), ipc = const cfg!(jnox_native_sync_ipc) as u8,
            user = const cfg!(x86_user) as u8);

#[cfg(x86_supervision)]
#[path = "supervision.rs"]
pub(super) mod supervision;
#[cfg(x86_supervision)]
#[path = "super_clock.rs"]
mod super_clock;
#[cfg(x86_supervision)]
#[path = "super_policy.rs"]
mod super_policy;
#[cfg(x86_native_apps)]
#[path = "multiboot.rs"]
mod multiboot;
#[cfg(all(x86_native_apps, not(x86_supervision)))]
#[path = "native_apps.rs"]
pub(super) mod native;

#[cfg(all(x86_user, not(x86_native_apps)))]
#[path = "user.rs"]
mod user;

#[cfg(all(jnox_native_sync_ipc, not(x86_native_apps)))]
#[path = "ipc.rs"]
mod ipc;

const STACK_BYTES: usize = 16384;
#[cfg(not(x86_native_apps))]
const PRIORITIES: [u8; 2] = if cfg!(any(x86_ipc_faults, x86_ipc_idle, x86_user)) { [8, 7] } else { [7, 7] };

#[repr(align(16384))]
struct Stack([u8; STACK_BYTES]);

// In switch.S the software-saved registers and reason precede the CPU frame.
#[cfg(jnox_native_sync_ipc)]
mod regs {
    pub const RAX: usize = 14;
    pub const RDI: usize = 8;
    pub const RSI: usize = 9;
}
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
#[unsafe(no_mangle)]
static mut x86_idle_stack: Stack = Stack([0; STACK_BYTES]);
// One CPU. Only run() and interrupt gates access these, with IF clear.
#[cfg(not(x86_native_apps))]
static mut FRAMES: [usize; 2] = [0; 2];
#[cfg(not(x86_native_apps))]
static mut POLICY: Option<Fixed> = None;
#[cfg(not(x86_native_apps))]
static INTERRUPTS: [AtomicU64; 2] = [const { AtomicU64::new(0) }; 2];

unsafe extern "C" {
    fn x86_timer_gate();
    fn x86_yield_gate();
    fn x86_exit_gate();
    #[cfg(any(not(x86_native_apps), x86_supervision))]
    fn x86_idle();
    #[cfg(any(not(x86_native_apps), x86_supervision))]
    fn x86_idle_woke();
    #[cfg(any(not(x86_native_apps), x86_supervision))]
    fn x86_enter(frame: usize) -> !;
    #[cfg(not(jnox_native_sync_ipc))]
    fn x86_wait_tick(counter: *const u64, cookie: u64) -> u64;
    #[cfg(jnox_native_sync_ipc)]
    fn x86_ipc_gate();
    #[cfg(x86_user)]
    fn x86_page_fault_gate();
}

pub(super) unsafe fn install_gates(base: *mut u128) {
    unsafe {
        for (vector, entry) in [(32, x86_timer_gate as *const ()), (48, x86_yield_gate as *const ()),
                                 (49, x86_exit_gate as *const ())] {
            base.add(vector).write(interrupt_gate(entry));
        }
        #[cfg(jnox_native_sync_ipc)]
        base.add(0x32).write(interrupt_gate(x86_ipc_gate as *const ()) |
                             if cfg!(x86_user) { 3 << 45 } else { 0 });
        #[cfg(x86_user)]
        base.add(14).write(interrupt_gate(x86_page_fault_gate as *const ()));
    }
}

fn stack_base(id: usize) -> usize {
    assert!(id < 2);
    unsafe { (&raw mut STACKS[id].0).cast::<u8>() as usize }
}

// Construct a first iretq frame only on an inactive stack. A saved idle IRQ
// frame can be returned directly when no task wakes on this tick.
unsafe fn initial_frame(base: usize, entry: *const ()) -> usize {
    let rsp = base + STACK_BYTES - 8;
    let frame = (rsp - size_of::<Frame>()) as *mut Frame;
    unsafe {
        frame.write(Frame { registers: [0; 15], reason: 0, rip: entry as usize,
                            cs: 8, flags: 2, rsp, ss: 16 });
    }
    frame as usize
}

#[cfg(not(x86_native_apps))]
pub(super) fn run() -> ! {
    let mode = if cfg!(x86_schedule = "fifo") {
        #[cfg(not(x86_user))]
        serial(b"POLICY FIFO\n");
        Mode::Fifo
    } else {
        serial(b"POLICY RR\n");
        Mode::RoundRobin(1)
    };
    let tasks = PRIORITIES.map(|priority| Config { priority, delay: 0 });
    let policy = Fixed::new(&tasks, mode, 0).unwrap();
    let first = policy.current().unwrap();
    #[cfg(all(jnox_native_sync_ipc, not(x86_user)))]
    serial(if cfg!(x86_ipc_idle) { b"IPC IDLE\n" } else if cfg!(x86_ipc_faults) {
        b"IPC FAULTS\n"
    } else { b"IPC SYNC\n" });
    unsafe {
        #[cfg(not(x86_user))]
        for (id, entry) in [task::<0> as *const (), task::<1> as *const ()].into_iter().enumerate() {
            FRAMES[id] = initial_frame(stack_base(id), entry);
        }
        #[cfg(x86_user)]
        user::prepare(first);
        POLICY = Some(policy);
        start_timer();
        x86_enter(FRAMES[first])
    }
}

#[cfg(not(x86_supervision))]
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

#[cfg(not(x86_user))]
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
#[cfg(not(x86_native_apps))]
unsafe extern "C" fn x86_dispatch(frame: *mut Frame) -> usize {
    // No reference to policy or stack memory crosses the assembly restore.
    let policy = unsafe { (*(&raw mut POLICY)).as_mut().unwrap() };
    let old = policy.current();
    let idle_base = (&raw mut x86_idle_stack) as usize;
    let base = old.map_or(idle_base, stack_base);
    let at = frame as usize;
    assert!((base..=base + STACK_BYTES - size_of::<Frame>()).contains(&at));
    if cfg!(x86_user) && old.is_some() {
        #[cfg(x86_user)]
        user::validate_entry(old.unwrap(), unsafe { &*frame });
    } else {
        assert!((base..base + STACK_BYTES).contains(&unsafe { (*frame).rsp }));
    }
    if let Some(id) = old {
        unsafe { FRAMES[id] = at };
    } else {
        assert_eq!(unsafe { (*frame).reason }, 0);
        assert_eq!(unsafe { (*frame).rip }, x86_idle_woke as *const () as usize);
        #[cfg(x86_ipc_idle)]
        {
            serial(b"IDLE RSP ");
            hex(unsafe { (*frame).rsp });
            serial(b" RIP ");
            hex(unsafe { (*frame).rip });
            serial(b"\n");
        }
    }
    let (action, name): (_, &[u8]) = match unsafe { (*frame).reason } {
        0 => {
            out(0x20, 0x20);
            x86_ticks.fetch_add(1, Relaxed);
            if let Some(id) = old {
                INTERRUPTS[id].fetch_add(1, Relaxed);
            }
            #[cfg(jnox_native_sync_ipc)]
            ipc::timer(policy, old, x86_ticks.load(Relaxed));
            (Action::Poll, b"IRQ ")
        }
        1 => (Action::Yield, b"YIELD "),
        2 => {
            #[cfg(jnox_native_sync_ipc)]
            ipc::exit(policy, old.unwrap(), x86_ticks.load(Relaxed));
            (Action::Exit, b"EXIT ")
        }
        #[cfg(all(jnox_native_sync_ipc, not(x86_user)))]
        3 => ipc::handle(policy, old.unwrap(), x86_ticks.load(Relaxed)),
        #[cfg(x86_user)]
        3 => (user::syscall(policy, old.unwrap(), frame), b"RUN "),
        #[cfg(x86_user)]
        reason if reason >> 63 != 0 => (user::page_fault(policy, old.unwrap(), unsafe { &*frame }), b"RUN "),
        _ => panic!(),
    };
    assert_eq!(policy.event(x86_ticks.load(Relaxed), action), Some(true));
    serial(name);
    if let Some(id) = old { digit(id); } else { serial(b"IDLE"); }
    serial(b" ");
    if let Some(next) = policy.current() {
        digit(next);
        serial(b"\n");
        #[cfg(x86_user)]
        unsafe { user::activate(next) };
        return unsafe { FRAMES[next] };
    }
    if !policy.finished() {
        #[cfg(x86_ipc_idle)]
        assert!(ipc::both_blocked());
        serial(b"IDLE\n");
        // Never construct a new frame on the stack we are currently using.
        return if old.is_none() { at } else {
            unsafe { initial_frame(idle_base, x86_idle as *const ()) }
        };
    }
    serial(b"END\nJNOX x86_64 READY\n");
    out(0xf4, 0x10);
    unsafe { x86_trap() }
}
