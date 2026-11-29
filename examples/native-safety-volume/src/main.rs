#![no_std]
#![no_main]

use core::{fmt::{self, Write}, panic::PanicInfo};
use jnox_native::{block, safety_volume::{Client, MAX_FILE}};

const PATH: &[u8] = b"/safe/config";
const REPLACEMENT: &[u8] = include_bytes!(env!("JNOX_SAFE_REPLACEMENT"));

struct Line { bytes: [u8; 128], used: usize }

impl fmt::Write for Line {
    fn write_str(&mut self, s: &str) -> fmt::Result {
        let end = self.used + s.len();
        self.bytes.get_mut(self.used..end).ok_or(fmt::Error)?.copy_from_slice(s.as_bytes());
        self.used = end;
        Ok(())
    }
}

fn report(args: fmt::Arguments<'_>) -> Result<(), i64> {
    extern "C" { fn write(fd: i32, data: *const u8, len: usize) -> isize; }
    let mut line = Line { bytes: [0; 128], used: 0 };
    writeln!(line, "{args}").map_err(|_| -5i64)?;
    if unsafe { write(1, line.bytes.as_ptr(), line.used) } != line.used as isize { return Err(-5); }
    Ok(())
}

fn check_error(result: Result<(), i64>, expected: i64) -> Result<(), i64> {
    if result == Err(expected) { Ok(()) } else { Err(-5) }
}

fn run(mode: &[u8]) -> Result<(), i64> {
    let (path, mode): (&[u8], &[u8]) = match mode.strip_prefix(b"cal-") {
        Some(command) => (b"/safe/calibration", command),
        None => (PATH, mode),
    };
    let mut client = Client::new(1, u64::MAX);
    check_error(block::capacity().map(|_| ()), -13)?;
    report(format_args!("SAFE RAW -13"))?;
    let mut buf = [0xa5; MAX_FILE];
    if mode != b"corrupt" {
        check_error(client.read(b"/safe/missing", &mut buf).map(|_| ()), -2)?;
        report(format_args!("SAFE NAME -2"))?;
    }
    match mode {
        b"read" => {
            let (generation, length) = client.read(path, &mut buf)?;
            report(format_args!("SAFE READ {generation} {length}"))?;
            for (part, bytes) in buf[..length].chunks(32).enumerate() {
                let mut hex = Line { bytes: [0; 128], used: 0 };
                for b in bytes { write!(hex, "{b:02x}").map_err(|_| -5i64)?; }
                let text = core::str::from_utf8(&hex.bytes[..hex.used]).map_err(|_| -5i64)?;
                report(format_args!("SAFE DATA {} {text}", part * 32))?;
            }
        }
        b"replace" => {
            let generation = client.replace(path, REPLACEMENT)?;
            report(format_args!("SAFE ACK {generation}"))?;
        }
        b"corrupt" => {
            check_error(client.read(path, &mut buf).map(|_| ()), -74)?;
            if buf.iter().any(|&b| b != 0xa5) { return Err(-5); }
            report(format_args!("SAFE ERROR -74"))?;
        }
        b"deny" | b"noflush" | b"ioerr" | b"degraded" => {
            let expected = match mode { b"deny" => -13, b"noflush" => -95, b"degraded" => -30, _ => -5 };
            check_error(client.replace(path, REPLACEMENT).map(|_| ()), expected)?;
            report(format_args!("SAFE ERROR {expected}"))?;
            if mode == b"ioerr" {
                check_error(client.read(path, &mut buf).map(|_| ()), -5)?;
                if buf.iter().any(|&b| b != 0xa5) { return Err(-5); }
                report(format_args!("SAFE QUARANTINED -5"))?;
            }
        }
        _ => return Err(-22),
    }
    Ok(())
}

#[no_mangle]
pub unsafe extern "C" fn main(argc: i32, argv: *const *const u8) -> i32 {
    if argc != 2 || argv.is_null() { return 121; }
    let role = unsafe { *argv.add(1) };
    if role.is_null() { return 121; }
    let Some(len) = (0..=12).find(|&i| unsafe { *role.add(i) } == 0) else { return 121; };
    let mode = unsafe { core::slice::from_raw_parts(role, len) };
    // The resident broker keeps running, so the kernel's final all-slots-exited
    // report is not a terminal marker for this workload.
    match run(mode).and_then(|()| report(format_args!("SAFE COMPLETE 120"))) {
        Ok(()) => 120,
        Err(error) => { let _ = report(format_args!("SAFE UNEXPECTED {error}")); 121 }
    }
}

#[panic_handler]
fn panic(_: &PanicInfo<'_>) -> ! { jnox_native::exit(122) }
