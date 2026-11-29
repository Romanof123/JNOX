#![no_std]
#![no_main]

use core::{fmt::{self, Write}, panic::PanicInfo};
use jnox_native::{block, media_fs::Client};

const FILE: &[u8] = b"/media/DOCS/HELLO.BIN";
const CHUNK: usize = 511;

struct Line { bytes: [u8; 112], used: usize }

impl Write for Line {
    fn write_str(&mut self, text: &str) -> fmt::Result {
        let end = self.used + text.len();
        self.bytes.get_mut(self.used..end).ok_or(fmt::Error)?.copy_from_slice(text.as_bytes());
        self.used = end;
        Ok(())
    }
}

fn report(args: fmt::Arguments<'_>) -> Result<(), i64> {
    extern "C" { fn write(fd: i32, data: *const u8, len: usize) -> isize; }
    let mut row = Line { bytes: [0; 112], used: 0 };
    writeln!(row, "{args}").map_err(|_| -5i64)?;
    if unsafe { write(1, row.bytes.as_ptr(), row.used) } != row.used as isize { return Err(-5); }
    Ok(())
}

fn read_fixture(client: &mut Client) -> Result<(), i64> {
    let mut buffer = [0xa5; CHUNK];
    if client.write_at(FILE, 0, b"x") != Err(-30) { return Err(-5); }
    report(format_args!("MEDIA WRITE -30"))?;
    if client.read_at(b"/media/NONE.BIN", 0, &mut buffer) != Err(-2) { return Err(-5); }
    report(format_args!("MEDIA MISSING -2"))?;
    if client.read_at(b"/media/../DOCS/HELLO.BIN", 0, &mut buffer) != Err(-22) { return Err(-5); }
    report(format_args!("MEDIA TRAVERSAL -22"))?;
    if client.read_at(b"/media/EMPTY.BIN", 0, &mut buffer)? != (0, 0) ||
        buffer.iter().any(|&v| v != 0xa5) { return Err(-5); }
    report(format_args!("MEDIA EMPTY 0 0"))?;
    read_file(client, b"/media/ROOT.BIN", true)?;
    read_file(client, FILE, false)
}

fn read_file(client: &mut Client, path: &[u8], root_file: bool) -> Result<(), i64> {
    let mut buffer = [0u8; CHUNK];
    let (kind, data_tag) = if root_file { ("ROOT", "ROOTDATA") } else { ("FILE", "DATA") };
    let mut offset: u64 = 0;
    let mut total = None;
    loop {
        let (size, copied) = client.read_at(path, offset, &mut buffer)?;
        if let Some(known) = total {
            if known != size { return Err(-5); }
        } else {
            if size == 0 || size > (1 << 20) { return Err(-5); }
            report(format_args!("MEDIA {kind} {size}"))?;
            total = Some(size);
        }
        if copied == 0 {
            if offset != size { return Err(-5); }
            let mut sentinel = [0xa5; 7];
            if client.read_at(path, u64::MAX, &mut sentinel)? != (size, 0) || sentinel != [0xa5; 7] {
                return Err(-5);
            }
            if root_file { return Ok(()); }
            return report(format_args!("MEDIA EOF {size} 0"));
        }
        for chunk in buffer[..copied].chunks(32) {
            let mut hex = Line { bytes: [0; 112], used: 0 };
            for b in chunk { write!(hex, "{b:02x}").map_err(|_| -5i64)?; }
            let text = core::str::from_utf8(&hex.bytes[..hex.used]).map_err(|_| -5i64)?;
            report(format_args!("MEDIA {data_tag} {offset} {text}"))?;
            offset += chunk.len() as u64;
        }
    }
}

fn patch_bytes() -> Result<[u8; 43], i64> {
    let text = option_env!("JNOX_MEDIA_WRITE_HEX").ok_or(-22i64)?.as_bytes();
    let mut data = [0u8; 43];
    if text.len() != data.len() * 2 { return Err(-22); }
    for (byte, pair) in data.iter_mut().zip(text.chunks_exact(2)) {
        let digit = |c: u8| char::from(c).to_digit(16).map(|n| n as u8).ok_or(-22i64);
        *byte = digit(pair[0])? << 4 | digit(pair[1])?;
    }
    Ok(data)
}

fn write_fixture(client: &mut Client, mode: &[u8]) -> Result<(), i64> {
    let bytes = patch_bytes()?;
    if mode == b"noflush" {
        if client.write_at(FILE, 509, &bytes) != Err(-95) { return Err(-5); }
        return report(format_args!("MEDIA NOFLUSH -95"));
    }
    let mut observed = [0xa5; 43];
    if mode == b"flusherr" {
        if client.write_at(FILE, 509, &bytes) != Err(-5) { return Err(-5); }
        report(format_args!("MEDIA FLUSHERR -5"))?;
        if client.read_at(FILE, 509, &mut observed) != Err(-5) || observed != [0xa5; 43] ||
            client.write_at(FILE, 509, &bytes) != Err(-5) { return Err(-5); }
        return report(format_args!("MEDIA QUARANTINE -5 -5"));
    }
    if client.write_at(b"/media/NONE.BIN", 0, &bytes) != Err(-2) { return Err(-5); }
    report(format_args!("MEDIA WRITE MISSING -2"))?;
    let (size, n) = client.read_at(FILE, 509, &mut observed)?;
    if n != bytes.len() || observed == bytes { return Err(-5); }
    if client.write_at(FILE, size - 1, &bytes) != Err(-27) { return Err(-5); }
    report(format_args!("MEDIA WRITE GROW -27"))?;
    if mode == b"doswrite" {
        if client.write_at(b"/media/ROOT.BIN", 0, &bytes[..1]) != Err(-13) { return Err(-5); }
        report(format_args!("MEDIA WRITE PROTECTED -13"))?;
    }
    if client.write_at(FILE, 509, &bytes)? != bytes.len() { return Err(-5); }
    report(format_args!("MEDIA WRITE 509 43"))?;
    if client.read_at(FILE, 509, &mut observed)? != (size, bytes.len()) || observed != bytes {
        return Err(-5);
    }
    let mut hex = Line { bytes: [0; 112], used: 0 };
    for b in observed { write!(hex, "{b:02x}").map_err(|_| -5i64)?; }
    let text = core::str::from_utf8(&hex.bytes[..hex.used]).map_err(|_| -5i64)?;
    report(format_args!("MEDIA WRITE READBACK 509 {text}"))
}

fn run(mode: &[u8]) -> Result<(), i64> {
    if block::capacity() != Err(-13) { return Err(-5); }
    report(format_args!("MEDIA RAW -13"))?;
    let mut client = Client::new(1, u64::MAX);
    match mode {
        b"read" => read_fixture(&mut client)?,
        b"write" | b"doswrite" | b"noflush" | b"flusherr" => write_fixture(&mut client, mode)?,
        b"reject" => {
            let mut sentinel = [0xa5; 512];
            let error = client.read_at(FILE, 0, &mut sentinel).err().ok_or(-5i64)?;
            if sentinel != [0xa5; 512] { return Err(-5); }
            report(format_args!("MEDIA ERROR {error}"))?;
        }
        _ => return Err(-22),
    }
    report(format_args!("MEDIA COMPLETE 120"))
}

#[no_mangle]
pub unsafe extern "C" fn main(argc: i32, argv: *const *const u8) -> i32 {
    if argc != 2 || argv.is_null() { return 121; }
    let arg = unsafe { *argv.add(1) };
    if arg.is_null() { return 121; }
    let Some(n) = (0..=8).find(|&i| unsafe { *arg.add(i) } == 0) else { return 121; };
    match run(unsafe { core::slice::from_raw_parts(arg, n) }) {
        Ok(()) => 120,
        Err(e) => { let _ = report(format_args!("MEDIA UNEXPECTED {e}")); 121 }
    }
}

#[panic_handler]
fn panic(_: &PanicInfo<'_>) -> ! { jnox_native::exit(122) }
