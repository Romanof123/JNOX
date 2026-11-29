#![no_std]
#![no_main]

use core::panic::PanicInfo;
use jnox_native::{exit, ipc};

#[cfg(feature = "audit")]
mod audit_probe;

#[cfg(not(any(
    all(feature = "alpha", not(any(feature = "beta", feature = "echo"))),
    all(feature = "beta", not(any(feature = "alpha", feature = "echo"))),
    all(feature = "echo", not(any(feature = "alpha", feature = "beta"))),
)))]
compile_error!("select exactly one application identity: alpha, beta, or echo");

const ALPHA_REQUEST: u64 = 0x8f21_76c3_143c_498d;
const BETA_REQUEST: u64 = 0x4d83_69a5_0361_7b4e;

fn response(request: u64) -> u64 {
    request.rotate_left(17) ^ 0x3421_b06c_7510_a3e6
}

extern "C" {
    fn write(fd: i32, buffer: *const u8, len: usize) -> isize;
}

fn report(line: &[u8]) {
    if unsafe { write(1, line.as_ptr(), line.len()) } != line.len() as isize {
        exit(80);
    }
}

#[panic_handler]
fn panic(_: &PanicInfo<'_>) -> ! {
    report(b"POLICY PROBE FAILED panic\n");
    exit(81)
}

#[cfg(all(not(feature = "audit"), any(feature = "alpha", feature = "beta")))]
#[no_mangle]
pub extern "C" fn main(_argc: i32, _argv: *const *const u8) -> i32 {
    #[cfg(feature = "alpha")]
    let (peer, request, ceiling, allow, deny): (_, _, &[u8], &[u8], &[u8]) =
        (1, ALPHA_REQUEST, b"POLICY alpha peer EACCES\n", b"POLICY alpha echo REPLY\n", b"POLICY alpha echo EACCES\n");
    #[cfg(feature = "beta")]
    let (peer, request, ceiling, allow, deny): (_, _, &[u8], &[u8], &[u8]) =
        (0, BETA_REQUEST, b"POLICY beta peer EACCES\n", b"POLICY beta echo REPLY\n", b"POLICY beta echo EACCES\n");

    if ipc::call(peer, request, u64::MAX) != Err(-13) {
        report(b"POLICY PROBE FAILED peer\n");
        return 82;
    }
    report(ceiling);
    match ipc::call(2, request, u64::MAX) {
        Ok(word) if word == response(request) => report(allow),
        Err(-13) => report(deny),
        _ => {
            report(b"POLICY PROBE FAILED echo\n");
            return 83;
        }
    }
    0
}

#[cfg(all(not(feature = "audit"), feature = "echo"))]
#[no_mangle]
pub extern "C" fn main(_argc: i32, _argv: *const *const u8) -> i32 {
    report(b"POLICY echo ready\n");
    loop {
        let Ok((token, word)) = ipc::receive() else {
            report(b"POLICY PROBE FAILED receive\n");
            return 84;
        };
        match word {
            ALPHA_REQUEST => report(b"POLICY echo received alpha\n"),
            BETA_REQUEST => report(b"POLICY echo received beta\n"),
            _ => {
                report(b"POLICY PROBE FAILED request\n");
                return 85;
            }
        }
        if ipc::reply(token, response(word)).is_err() {
            report(b"POLICY PROBE FAILED reply\n");
            return 86;
        }
    }
}
