#![no_std]
#![no_main]

use core::panic::PanicInfo;
use jnox_native::media_fs::Client;

#[no_mangle]
pub extern "C" fn main(_: i32, _: *const *const u8) -> i32 {
    extern "C" { fn write(fd: i32, data: *const u8, len: usize) -> isize; }
    let mut client = Client::new(1, u64::MAX);
    let path = b"/media/DOCS/HELLO.BIN";
    let mut before = [0u8; 43];
    let mut after = [0u8; 43];
    let okay = client.read_at(path, 509, &mut before) == Ok((11917, 43))
        && client.write_at(path, 509, &[0x8d; 43]) == Err(-13)
        && client.read_at(path, 509, &mut after) == Ok((11917, 43))
        && before == after;
    let msg: &[u8] = if okay { b"IV ATTR EACCES READBACK PASS\n" } else { b"IV ATTR FAIL\n" };
    unsafe { write(1, msg.as_ptr(), msg.len()); }
    if okay { 120 } else { 121 }
}

#[panic_handler]
fn panic(_: &PanicInfo<'_>) -> ! { jnox_native::exit(122) }
