#![no_std]
#![no_main]

use core::{fmt::{self, Write}, panic::PanicInfo};
use jnox_native::block::{self, Metric, SECTOR_BYTES};

extern "C" {
    fn write(fd: i32, data: *const u8, length: usize) -> isize;
}

// One bounded console write keeps a record's fields and newline together.
struct Line {
    bytes: [u8; 192],
    length: usize,
}

impl Write for Line {
    fn write_str(&mut self, text: &str) -> fmt::Result {
        let end = self.length + text.len();
        let tail = self.bytes.get_mut(self.length..end).ok_or(fmt::Error)?;
        tail.copy_from_slice(text.as_bytes());
        self.length = end;
        Ok(())
    }
}

fn report(fields: fmt::Arguments<'_>) -> Result<(), i64> {
    let mut line = Line { bytes: [0; 192], length: 0 };
    line.write_fmt(fields).map_err(|_| -5)?;
    line.write_str("\n").map_err(|_| -5)?;
    // The C SDK copies these initialized bytes synchronously to fd 1.
    let written = unsafe { write(1, line.bytes.as_ptr(), line.length) };
    if written == line.length as isize { Ok(()) } else { Err(-5) }
}

fn check_denied() -> bool {
    let mut sector = [0; SECTOR_BYTES];
    let capacity = block::capacity();
    let submit = block::submit(0);
    let reap = block::reap(&mut sector);
    let metric = block::metric(Metric::Submitted);
    capacity == Err(-13) && submit == Err(-13) && reap == Err(-13) && metric == Err(-13)
}

fn reap_pending(sector: &mut [u8; SECTOR_BYTES]) -> Result<usize, i64> {
    for _ in 0..65_536 {
        match block::reap(sector) {
            Err(-11) => jnox_native::yield_now().map_err(|errno| -i64::from(errno))?,
            result => return result,
        }
    }
    Err(-110)
}

fn read_sector(lba: u64, ordinal: u64) -> Result<(), i64> {
    block::submit(lba)?;
    let mut sector = [0; SECTOR_BYTES];
    let length = reap_pending(&mut sector)?;
    let submitted = block::metric(Metric::Submitted)?;
    let completed = block::metric(Metric::Completed)?;
    let used_id = block::metric(Metric::LastUsedId)?;
    let used_length = block::metric(Metric::LastUsedLength)?;
    let status = block::metric(Metric::LastStatus)?;

    const HEX: &[u8; 16] = b"0123456789abcdef";
    for (index, chunk) in sector.chunks_exact(64).enumerate() {
        let mut text = [0; 128];
        for (&byte, pair) in chunk.iter().zip(text.chunks_exact_mut(2)) {
            pair[0] = HEX[usize::from(byte >> 4)];
            pair[1] = HEX[usize::from(byte & 15)];
        }
        let hex = core::str::from_utf8(&text).map_err(|_| -5)?;
        report(format_args!("NATIVE BLOCK DATA {lba} {} {hex}", index * 64))?;
    }
    report(format_args!(
        "NATIVE BLOCK DONE {lba} {length} {submitted} {completed} {used_id} {used_length} {status}"
    ))?;
    if submitted != ordinal || completed != ordinal || used_id != 0 ||
        used_length != SECTOR_BYTES as u64 + 1 || status != 0 {
        return Err(-5);
    }
    Ok(())
}

fn owner() -> Result<i32, i64> {
    let sectors = match block::capacity() {
        Ok(sectors) => sectors,
        Err(error) => {
            report(format_args!("NATIVE BLOCK OPEN {error}"))?;
            return match error { -19 => Ok(94), -30 => Ok(95), _ => Err(error) };
        }
    };
    report(format_args!("NATIVE BLOCK CAP {sectors}"))?;

    let before = block::metric(Metric::Submitted)?;
    let status = block::submit(sectors).err().unwrap_or(0);
    let after = block::metric(Metric::Submitted)?;
    report(format_args!("NATIVE BLOCK RANGE {sectors} {status} {before} {after}"))?;
    if status != -34 || before != 0 || after != before { return Err(-5); }

    for (i, lba) in [0, sectors / 2, sectors - 1].into_iter().enumerate() {
        read_sector(lba, i as u64 + 1)?;
    }
    Ok(93)
}

#[no_mangle]
pub unsafe extern "C" fn main(argc: i32, argv: *const *const u8) -> i32 {
    if argc != 2 || argv.is_null() { return 100; }
    // Native startup passes argc pointers to mapped, NUL-terminated arguments.
    let role = unsafe { *argv.add(1) };
    if role.is_null() { return 100; }
    let Some(length) = (0..=8).find(|&i| unsafe { *role.add(i) } == 0) else { return 100; };
    let name = unsafe { core::slice::from_raw_parts(role, length) };
    match name {
        b"denied" if check_denied() => 92,
        b"owner" => owner().unwrap_or(101),
        b"disabled" if block::capacity() == Err(-38) => 96,
        _ => 100,
    }
}

#[panic_handler]
fn panic(_: &PanicInfo<'_>) -> ! {
    jnox_native::exit(102)
}
