#![no_std]
#![no_main]

use core::{fmt::{self, Write}, panic::PanicInfo, time::Duration};
use jnox_native::{monotonic_time, sleep_until};

extern "C" {
    fn write(fd: i32, data: *const u8, length: usize) -> isize;
}

struct Line {
    data: [u8; 192],
    used: usize,
}

impl Write for Line {
    fn write_str(&mut self, s: &str) -> fmt::Result {
        let end = self.used + s.len();
        self.data.get_mut(self.used..end).ok_or(fmt::Error)?.copy_from_slice(s.as_bytes());
        self.used = end;
        Ok(())
    }
}

fn report(args: fmt::Arguments<'_>) -> Result<(), ()> {
    let mut line = Line { data: [0; 192], used: 0 };
    line.write_fmt(args).map_err(|_| ())?;
    line.write_str("\n").map_err(|_| ())?;
    let count = unsafe { write(1, line.data.as_ptr(), line.used) };
    if count == line.used as isize { Ok(()) } else { Err(()) }
}

fn now() -> Result<u64, ()> {
    u64::try_from(monotonic_time().map_err(|_| ())?.as_nanos()).map_err(|_| ())
}

fn sleep_to(ns: u64) -> Result<(), ()> {
    sleep_until(Duration::from_nanos(ns)).map_err(|_| ())
}

#[cfg(not(feature = "reader"))]
fn run() -> Result<i32, ()> {
    const PERIOD: u64 = 25_000_000;
    const DEADLINE: u64 = 15_000_000;
    const BUDGET: u64 = 5_000_000;
    let first = now()? + PERIOD;
    let mut jobs = [(0u64, 0u64, 0u64, 0u32); 5];
    let mut state = 0x529u32;
    for job in 0..5u64 {
        let release = first + job * PERIOD;
        sleep_to(release)?;
        let start = now()?;
        // Carry an observable sensor-filter surrogate state between activations.
        for sample in 0..256u32 {
            state = core::hint::black_box(state.rotate_left(5) ^ sample).wrapping_add(0x9e37_79b9);
        }
        let finish = now()?;
        jobs[job as usize] = (release, start, finish, state);
    }
    report(format_args!("RTWAIT CALENDAR {first} {PERIOD} {DEADLINE} {BUDGET} 5"))?;
    for (job, (release, start, finish, state)) in jobs.into_iter().enumerate() {
        report(format_args!("RTWAIT JOB {job} {release} {start} {finish} {state}"))?;
    }
    Ok(71)
}

#[cfg(feature = "reader")]
fn run() -> Result<i32, ()> {
    use jnox_native::block::{self, Metric};
    if block::capacity() != Ok(2) { return Err(()); }
    let mut data = [0xa5; block::SECTOR_BYTES];
    block::submit(1).map_err(|_| ())?;
    let submitted = now()?;
    let mut first_after = 0;
    let mut last_before = 0;
    let mut pending = 0u32;
    let length = loop {
        let before = now()?;
        match block::reap(&mut data) {
            Err(-11) if pending < 30 => {
                let after = now()?;
                if pending == 0 { first_after = after; }
                last_before = before;
                pending += 1;
                sleep_to(after + 30_000_000)?;
            }
            Ok(length) => break length,
            _ => return Err(()),
        }
    };
    let finished = now()?;
    let hash = data.iter().fold(2166136261u32, |h, &b| (h ^ u32::from(b)).wrapping_mul(16777619));
    let metric = |field| block::metric(field).map_err(|_| ());
    let submits = metric(Metric::Submitted)?;
    let completions = metric(Metric::Completed)?;
    let used_len = metric(Metric::LastUsedLength)?;
    let status = metric(Metric::LastStatus)?;
    // Console output is synchronous. Defer the reader's diagnostics beyond
    // the calendar so a fast control read cannot print inside the timed jobs.
    sleep_to(submitted + 250_000_000)?;
    report(format_args!("RTWAIT READ {submitted} {first_after} {last_before} {finished} {pending} {length} {hash} {submits} {completions} {used_len} {status}"))?;
    Ok(72)
}

#[no_mangle]
pub extern "C" fn main() -> i32 { run().unwrap_or(111) }

#[panic_handler]
fn panic(_: &PanicInfo<'_>) -> ! { jnox_native::exit(112) }
