#![no_std]
#![no_main]

use core::arch::asm;
use core::panic::PanicInfo;

fn exit(status: usize) -> ! {
    unsafe { asm!("int 0x32", "ud2", in("rax") 0x100usize, in("rdi") status, options(noreturn)) }
}

#[panic_handler]
fn panic(_: &PanicInfo) -> ! {
    exit(1)
}

// Exercise each bridge gate from the process without the graphics capability.
static mut CHECKS: u8 = 0;

#[no_mangle]
pub extern "C" fn _start() -> ! {
    for op in [0x120usize, 0x121, 0x122, 0x123] {
        let result: isize;
        unsafe {
            asm!("int 0x32", inlateout("rax") op => result, in("rdi") 65usize);
            if result != -1 {
                exit(2);
            }
            let checks = &raw mut CHECKS;
            core::ptr::write_volatile(checks, core::ptr::read_volatile(checks) + 1);
        }
    }
    exit(0)
}
