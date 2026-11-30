#![no_std]
#![no_main]

use core::arch::{asm, global_asm};
use core::panic::PanicInfo;
// Keep the separately compiled handler reachable from the architecture entry stub.
extern crate jnox_tee;

global_asm!(include_str!("entry.S"));

#[panic_handler]
fn panic(_: &PanicInfo<'_>) -> ! {
    // The trusted entry installed the secure vectors. This terminal path needs no stack.
    unsafe { asm!("b tee_panic_park", options(noreturn, nostack, nomem)) }
}
