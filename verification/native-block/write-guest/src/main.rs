#![no_std]
#![no_main]

use core::{fmt::{self, Write}, panic::PanicInfo};
use jnox_native::block::{self, Metric, SECTOR_BYTES};

// Each campaign supplies two complete, independently selected sector images.
static MIDDLE: &[u8; SECTOR_BYTES] = include_bytes!(env!("JNOX_BLOCK_PAYLOAD_MIDDLE"));
static LAST: &[u8; SECTOR_BYTES] = include_bytes!(env!("JNOX_BLOCK_PAYLOAD_LAST"));

extern "C" {
    fn write(fd: i32, data: *const u8, length: usize) -> isize;
}

struct Line {
    bytes: [u8; 192],
    used: usize,
}

impl Write for Line {
    fn write_str(&mut self, text: &str) -> fmt::Result {
        let end = self.used + text.len();
        self.bytes.get_mut(self.used..end).ok_or(fmt::Error)?.copy_from_slice(text.as_bytes());
        self.used = end;
        Ok(())
    }
}

fn report(fields: fmt::Arguments<'_>) -> Result<(), i64> {
    let mut line = Line { bytes: [0; 192], used: 0 };
    writeln!(line, "{fields}").map_err(|_| -5)?;
    // The kernel synchronously copies one complete line from the caller.
    let written = unsafe { write(1, line.bytes.as_ptr(), line.used) };
    if written == line.used as isize { Ok(()) } else { Err(-5) }
}

fn require(condition: bool) -> Result<(), i64> {
    if condition { Ok(()) } else { Err(-5) }
}

fn wait_for_completion() -> Result<usize, i64> {
    for _ in 0..65_536 {
        match block::reap_mutation() {
            Err(-11) => jnox_native::yield_now().map_err(|errno| -i64::from(errno))?,
            result => return result,
        }
    }
    Err(-110)
}

// Both ungranted roles probe the three real mutation operations. The reader
// also observes capacity and both ring cursors through its ordinary read grant.
fn denied(reader: bool) -> Result<i32, i64> {
    let reader_state = if reader {
        Some((block::capacity()?, block::metric(Metric::Submitted)?, block::metric(Metric::Completed)?))
    } else {
        None
    };
    let write_status = block::submit_write(0, MIDDLE).err().unwrap_or(0);
    let flush_status = block::submit_flush().err().unwrap_or(0);
    let reap_status = match block::reap_mutation() {
        Ok(length) => length as i64,
        Err(error) => error,
    };
    let exit = if let Some((capacity, before, completed)) = reader_state {
        let after = block::metric(Metric::Submitted)?;
        report(format_args!("NATIVE BLOCK READER {capacity} {write_status} {flush_status} {reap_status} {before} {after}"))?;
        require(before == 0 && after == before && completed == 0 && block::metric(Metric::Completed)? == completed)?;
        114
    } else {
        report(format_args!("NATIVE BLOCK DENIED {write_status} {flush_status} {reap_status}"))?;
        113
    };
    require((write_status, flush_status, reap_status) == (-13, -13, -13))?;
    Ok(exit)
}

fn noflush() -> Result<i32, i64> {
    let capacity = block::capacity()?;
    let feature = block::metric(Metric::FlushNegotiated)?;
    let before = block::metric(Metric::Submitted)?;
    let status = block::submit_flush().err().unwrap_or(0);
    let after = block::metric(Metric::Submitted)?;
    report(format_args!("NATIVE BLOCK NOFLUSH {capacity} {status} {before} {after} {feature}"))?;
    require(feature == 0 && status == -95 && before == 0 && after == before && block::metric(Metric::Completed)? == 0)?;
    Ok(115)
}

struct Completion {
    length: usize,
    submitted: u64,
    completed: u64,
    id: u64,
    used_length: u64,
    status: u64,
}

impl Completion {
    fn observe() -> Result<Self, i64> {
        Ok(Self {
            length: wait_for_completion()?,
            submitted: block::metric(Metric::Submitted)?,
            completed: block::metric(Metric::Completed)?,
            id: block::metric(Metric::LastUsedId)?,
            used_length: block::metric(Metric::LastUsedLength)?,
            status: block::metric(Metric::LastStatus)?,
        })
    }

    fn check(&self, ordinal: u64, length: usize) -> Result<(), i64> {
        require(self.length == length && self.submitted == ordinal && self.completed == ordinal
            && self.id == 0 && self.used_length == 1 && self.status == 0)
    }
}

impl fmt::Display for Completion {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{} {} {} {} {} {}", self.length, self.submitted, self.completed,
            self.id, self.used_length, self.status)
    }
}

fn writer() -> Result<i32, i64> {
    let capacity = match block::capacity() {
        Ok(sectors) => sectors,
        Err(error) => {
            report(format_args!("NATIVE BLOCK OPEN {error}"))?;
            return if error == -30 { Ok(116) } else { Err(error) };
        }
    };
    report(format_args!("NATIVE BLOCK CAP {capacity}"))?;
    let feature = block::metric(Metric::FlushNegotiated)?;
    report(format_args!("NATIVE BLOCK FEATURE {feature}"))?;
    require(capacity >= 3 && feature == 1)?;
    let before = block::metric(Metric::Submitted)?;
    let range_status = block::submit_write(capacity, MIDDLE).err().unwrap_or(0);
    let after = block::metric(Metric::Submitted)?;
    report(format_args!("NATIVE BLOCK WRANGE {capacity} {range_status} {before} {after}"))?;
    require(range_status == -34 && before == 0 && after == before && block::metric(Metric::Completed)? == 0)?;

    for (i, (lba, payload)) in [(capacity / 2, MIDDLE), (capacity - 1, LAST)].into_iter().enumerate() {
        block::submit_write(lba, payload)?;
        if i == 0 {
            let before = block::metric(Metric::Submitted)?;
            let busy = block::submit_flush().err().unwrap_or(0);
            let after = block::metric(Metric::Submitted)?;
            let completed = block::metric(Metric::Completed)?;
            report(format_args!("NATIVE BLOCK BUSY {busy} {before} {after} {completed}"))?;
            require(busy == -16 && before == 1 && after == before && completed == 0)?;
        }
        let completion = Completion::observe()?;
        report(format_args!("NATIVE BLOCK WRITE {lba} {completion}"))?;
        completion.check(i as u64 + 1, SECTOR_BYTES)?;
    }
    block::submit_flush()?;
    let completion = Completion::observe()?;
    report(format_args!("NATIVE BLOCK FLUSH {completion}"))?;
    completion.check(3, 0)?;
    Ok(112)
}

#[no_mangle]
pub unsafe extern "C" fn main(argc: i32, argv: *const *const u8) -> i32 {
    if argc != 2 || argv.is_null() { return 100; }
    // Native startup passes mapped, NUL-terminated strings for each argument.
    let role = unsafe { *argv.add(1) };
    if role.is_null() { return 100; }
    let Some(length) = (0..=7).find(|&i| unsafe { *role.add(i) } == 0) else { return 100; };
    let name = unsafe { core::slice::from_raw_parts(role, length) };
    let result = match name {
        b"denied" => denied(false),
        b"reader" => denied(true),
        b"noflush" => noflush(),
        b"writer" => writer(),
        _ => return 100,
    };
    result.unwrap_or(101)
}

#[panic_handler]
fn panic(_: &PanicInfo<'_>) -> ! {
    jnox_native::exit(102)
}
