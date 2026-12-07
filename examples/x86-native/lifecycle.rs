#![no_std]
#![no_main]

use core::arch::asm;
use core::panic::PanicInfo;
use core::ptr::{read_volatile, write_volatile};

static mut COOKIE: u32 = 0x1234_abcd;
static mut SCRATCH: [u32; 8] = [0; 8];

fn exit(status: usize) -> ! {
    unsafe { asm!("int 0x32", "ud2", in("rax") 0x100usize, in("rdi") status, options(noreturn)) }
}

#[panic_handler]
fn panic(_: &PanicInfo) -> ! {
    exit(0xe0)
}

#[no_mangle]
pub unsafe extern "C" fn _start(argc: usize, argv: *const *const u8) -> ! {
    if argc != 2 || argv.is_null() || !(*argv.add(2)).is_null() {
        exit(0xe1);
    }
    let name = *argv;
    let arg = *argv.add(1);
    if name.is_null() || arg.is_null() {
        exit(0xe1);
    }
    for (offset, expected) in b"rust\0".iter().enumerate() {
        if *name.add(offset) != *expected {
            exit(0xe1);
        }
    }
    let round = *arg;
    if !matches!(round, b'1' | b'2') || *arg.add(1) != 0 {
        exit(0xe1);
    }
    let scratch = (&raw mut SCRATCH).cast::<u32>();
    if read_volatile(&raw const COOKIE) != 0x1234_abcd {
        exit(0xe2);
    }
    write_volatile(&raw mut COOKIE, u32::from(round));
    for index in 0..8 {
        if read_volatile(scratch.add(index)) != 0 {
            exit(0xe2);
        }
        write_volatile(scratch.add(index), u32::from(round) + index as u32);
    }
    exit(usize::from(round))
}
