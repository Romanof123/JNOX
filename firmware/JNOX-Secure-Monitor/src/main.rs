#![no_std]
#![no_main]

use core::arch::global_asm;
use core::panic::PanicInfo;

global_asm!(include_str!("monitor.S"), options(raw));

// monitor.S owns a 16-byte aligned EL3 stack. Its immutable input frames
// survive the entire call and never overlap the Rust callee's stack.
#[no_mangle]
extern "C" fn monitor_accepts_request(fid: u64) -> bool {
    jnox_monitor::accepts_request(fid)
}

#[no_mangle]
extern "C" fn monitor_accepts_completion(request: &[u64; 8], reply: &[u64; 5]) -> bool {
    jnox_monitor::accepts_completion(request, reply)
}

#[panic_handler]
fn panic(_: &PanicInfo) -> ! {
    // SAFETY: All Rust executes at EL3h. The fault landing never returns
    // and neither reads the current stack nor writes the lower worlds.
    unsafe { core::arch::asm!("b monitor_fault", options(noreturn, nostack)) }
}
