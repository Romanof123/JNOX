#![no_std]
#![no_main]

use core::arch::{asm, global_asm};
use core::panic::PanicInfo;
use core::sync::atomic::AtomicU64;
#[cfg(not(any(x86_schedule = "fifo", x86_schedule = "rr")))]
use core::sync::atomic::Ordering;

#[allow(dead_code, unexpected_cfgs)]
#[path = "../../kernel/src/fixed_policy.rs"]
mod fixed_policy;
#[allow(dead_code, unexpected_cfgs)]
#[path = "../../kernel/src/ready_queue.rs"]
mod ready_queue;
#[cfg(jnox_native_sync_ipc)]
#[allow(dead_code, unexpected_cfgs)]
#[path = "../../kernel/src/sync_ipc.rs"]
mod sync_ipc;

#[cfg(not(any(x86_schedule = "fifo", x86_schedule = "rr")))]
use fixed_policy::{Action, Config, Fixed, Mode};

#[cfg(any(x86_schedule = "fifo", x86_schedule = "rr"))]
mod schedule;
#[cfg(x86_user)]
mod user_arch;

#[cfg(x86_native_apps)]
mod native_elf;

global_asm!(include_str!("start.S"), native = const cfg!(x86_native_apps) as u8, supervision = const cfg!(x86_supervision) as u8);

#[unsafe(no_mangle)]
static x86_ticks: AtomicU64 = AtomicU64::new(0);

unsafe extern "C" {
    #[cfg(not(any(x86_schedule = "fifo", x86_schedule = "rr")))]
    fn x86_irq0();
    fn x86_trap() -> !;
}

fn out(port: u16, value: u8) {
    unsafe { asm!("out dx, al", in("dx") port, in("al") value, options(nostack, preserves_flags)) }
}

fn input(port: u16) -> u8 {
    let value;
    unsafe { asm!("in al, dx", in("dx") port, out("al") value, options(nostack, preserves_flags)) }
    value
}

fn serial(bytes: &[u8]) {
    for &byte in bytes {
        while input(0x3fd) & 0x20 == 0 {
            core::hint::spin_loop();
        }
        out(0x3f8, byte);
    }
}

fn interrupt_gate(handler: *const ()) -> u128 {
    let addr = handler as usize as u128;
    (addr & 0xffff) | (8 << 16) | (0x8e00 << 32) | ((addr >> 16) << 48)
}

#[repr(C, packed)]
struct Idtr {
    limit: u16,
    base: *const u128,
}

fn start_timer() {
    static mut TABLE: [u128; 256] = [0; 256];
    unsafe {
        let base = (&raw mut TABLE).cast::<u128>();
        for index in 0..256 {
            base.add(index).write(interrupt_gate(x86_trap as *const ()));
        }
        #[cfg(not(any(x86_schedule = "fifo", x86_schedule = "rr")))]
        base.add(32).write(interrupt_gate(x86_irq0 as *const ()));
        #[cfg(any(x86_schedule = "fifo", x86_schedule = "rr"))]
        schedule::install_gates(base);
        let idtr = Idtr { limit: 4095, base };
        asm!("lidt [{}]", in(reg) &idtr, options(readonly, nostack, preserves_flags));
    }
    for (port, value) in [
        (0x20, 0x11), (0xa0, 0x11), (0x21, 32), (0xa1, 40),
        (0x21, 4), (0xa1, 2), (0x21, 1), (0xa1, 1),
        (0x21, 0xfe), (0xa1, 0xff), (0x43, 0x34),
        (0x40, 11932_u16 as u8), (0x40, (11932_u16 >> 8) as u8),
    ] {
        out(port, value);
    }
}

#[unsafe(no_mangle)]
extern "C" fn x86_kernel_main(_boot_info: usize) -> ! {
    for (port, value) in [(0x3f9, 0), (0x3fb, 0x80), (0x3f8, 1), (0x3f9, 0),
                          (0x3fb, 3), (0x3fa, 7), (0x3fc, 3)] {
        out(port, value);
    }
    serial(b"JNOX x86_64 LONG MODE\n");
    #[cfg(x86_supervision)]
    schedule::supervision::run(_boot_info);
    #[cfg(all(x86_native_apps, not(x86_supervision)))]
    schedule::native::run(_boot_info);
    #[cfg(all(not(x86_native_apps), any(x86_schedule = "fifo", x86_schedule = "rr")))]
    schedule::run();
    #[cfg(not(any(x86_schedule = "fifo", x86_schedule = "rr")))]
    boot_probe()
}

#[cfg(not(any(x86_schedule = "fifo", x86_schedule = "rr")))]
fn boot_probe() -> ! {
    let tasks = [Config { priority: 7, delay: 0 }; 2];
    let mut fifo = Fixed::new(&tasks, Mode::Fifo, 0).unwrap();
    let mut rr = Fixed::new(&tasks, Mode::RoundRobin(1), 0).unwrap();
    assert_eq!((fifo.current(), rr.current()), (Some(0), Some(0)));
    start_timer();
    for tick in 1..=3 {
        while x86_ticks.load(Ordering::Relaxed) < tick {
            unsafe { asm!("sti", "hlt", "cli", options(nostack)) }
        }
        let now = x86_ticks.load(Ordering::Relaxed);
        assert_eq!(now, tick);
        fifo.event(now, Action::Poll).unwrap();
        rr.event(now, Action::Poll).unwrap();
        assert_eq!(fifo.current(), Some(0));
        assert_eq!(rr.current(), Some((tick % 2) as usize));
        serial(b"IRQ0 FIFO=0 RR=");
        serial(if tick % 2 == 1 { b"1\n" } else { b"0\n" });
    }
    serial(b"JNOX x86_64 READY\n");
    out(0xf4, 0x10);
    unsafe { x86_trap() }
}

#[panic_handler]
fn panic(_: &PanicInfo) -> ! {
    serial(b"JNOX x86_64 PANIC\n");
    out(0xf4, 0x11);
    unsafe { x86_trap() }
}
