use core::arch::asm;
use core::fmt::{self, Write};
use core::ptr::{read_volatile, write_volatile};

use crate::{arch::tee::storage_call, uart_write};

const BEGIN: u64 = 0xc300_4a10;
const COMPLETE: u64 = 0xc300_4a11;
const POLL: u64 = 0xc300_4a12;
const FAIL: u64 = 0xc300_4a13;
const INITIAL: u64 = 0x4346_4731;
const REFERENCE: u64 = 0x4346_4732;
const HZ: u64 = 62_500_000;
const DEADLINE: u64 = 1_250_000;
const CALLS: usize = 25;
type Check<T> = Result<T, &'static str>;

struct Uart;

impl Write for Uart {
    fn write_str(&mut self, value: &str) -> fmt::Result {
        uart_write(value.as_bytes());
        Ok(())
    }
}

fn counter() -> u64 {
    let ticks;
    unsafe {
        asm!("isb", "mrs {ticks}, cntpct_el0", "isb",
             ticks = out(reg) ticks, options(nostack, preserves_flags));
    }
    ticks
}

fn check_platform() -> Check<()> {
    let (el, mpidr, midr, hz): (u64, u64, u64, u64);
    unsafe {
        asm!("mrs {el}, CurrentEL", "mrs {mpidr}, mpidr_el1", "mrs {midr}, midr_el1",
             "mrs {hz}, cntfrq_el0", el = out(reg) el, mpidr = out(reg) mpidr,
             midr = out(reg) midr, hz = out(reg) hz, options(nostack, preserves_flags));
    }
    let el = el >> 2;
    let _ = writeln!(Uart, "JNOX TEE STORAGE CLOCK el={el} mpidr={mpidr:#x} midr={midr:#x} hz={hz} deadline={DEADLINE}");
    if el != 1 || mpidr & 0x00ff_00ff_ffff != 0 || midr >> 24 != 0x41
        || (midr >> 4) & 0xfff != 0xd08 || hz != HZ
    {
        return Err("platform");
    }
    Ok(())
}

#[derive(Clone, Copy)]
struct Call {
    case: &'static str,
    fid: u64,
    arg1: u64,
    arg2: u64,
    before: u64,
    after: u64,
    reply: [u64; 4],
}

struct Foreground {
    before: u64,
    after: u64,
    bytes: u32,
    checksum: u32,
}

// Independent observers can also inspect this pair in non-secure kernel RAM.
#[unsafe(no_mangle)]
static mut jnox_tee_storage_progress: [u32; 2] = [0; 2];

fn foreground() -> Foreground {
    static INPUT: &[u8; 25] = b"JNOX nonsecure foreground";
    let before = counter();
    let mut digest = 0x811c_9dc5u32;
    for (i, byte) in INPUT.iter().enumerate() {
        let byte = unsafe { read_volatile(byte) };
        digest = (digest ^ u32::from(byte)).wrapping_mul(16_777_619);
        unsafe { write_volatile(&raw mut jnox_tee_storage_progress, [(i + 1) as u32, digest]) };
    }
    let [bytes, checksum] = unsafe { read_volatile(&raw const jnox_tee_storage_progress) };
    Foreground { before, after: counter(), bytes, checksum }
}

struct Trace {
    calls: [Option<Call>; CALLS],
    count: usize,
    foreground: Option<Foreground>,
}

impl Trace {
    fn invoke(&mut self, case: &'static str, fid: u64, arg1: u64, arg2: u64) -> Check<Call> {
        let slot = self.calls.get_mut(self.count).ok_or("trace-capacity")?;
        let before = counter();
        let reply = storage_call(fid, arg1, arg2);
        let after = counter();
        let call = Call { case, fid, arg1, arg2, before, after, reply };
        *slot = Some(call);
        self.count += 1;
        if after < before {
            return Err("counter-regressed");
        }
        Ok(call)
    }

    fn begin(&mut self, case: &'static str, previous: u64) -> Check<Call> {
        let call = self.invoke(case, BEGIN, 0, 0)?;
        let ticket = call.reply[1];
        if call.reply != [0, ticket, 0, 0] || ticket <= previous {
            return Err(case);
        }
        Ok(call)
    }

    fn expect(&mut self, case: &'static str, fid: u64, arg1: u64, arg2: u64,
              status: i64, value: u64) -> Check<Call> {
        let call = self.invoke(case, fid, arg1, arg2)?;
        if call.reply != [status as u64, value, 0, 0] {
            return Err(case);
        }
        Ok(call)
    }

    fn print(&self) {
        for c in self.calls.iter().flatten() {
            let [status, out1, out2, out3] = c.reply;
            let _ = writeln!(Uart, "JNOX TEE STORAGE CALL case={} fid={:#010x} arg1={} arg2={:#x} before={} after={} status={} out1={out1} out2={out2} out3={out3}",
                c.case, c.fid, c.arg1, c.arg2, c.before, c.after, status as i64);
        }
        if let Some(f) = &self.foreground {
            let _ = writeln!(Uart, "JNOX TEE STORAGE FOREGROUND before={} after={} bytes={} checksum={:#010x}",
                f.before, f.after, f.bytes, f.checksum);
        }
    }
}

// The outer EL1 stamps include all transition time for both secure operations.
fn timely(begin: Call, call: Call) -> Check<()> {
    if call.before < begin.after || call.after - begin.before >= DEADLINE {
        return Err(call.case);
    }
    Ok(())
}

fn past_deadline(begin: Call, call: Call) -> Check<()> {
    if call.before.checked_sub(begin.after).ok_or("counter-regressed")? <= DEADLINE {
        return Err(call.case);
    }
    Ok(())
}

fn wait_past(begin: Call) -> Check<()> {
    let mut previous = begin.after;
    for _ in 0..32_000_000 {
        let now = counter();
        if now < previous {
            return Err("counter-regressed");
        }
        if now - begin.after > DEADLINE {
            return Ok(());
        }
        previous = now;
    }
    Err("counter-stalled")
}

fn run(t: &mut Trace) -> Check<()> {
    check_platform()?;
    t.expect("initial", POLL, 0, 0, 0, INITIAL)?;
    let direct = t.begin("direct-begin", 0)?;
    t.foreground = Some(foreground());
    let busy = t.expect("direct-busy", BEGIN, 0, 0, -16, 0)?;
    timely(direct, busy)?;
    let f = t.foreground.as_ref().ok_or("foreground")?;
    if f.before < direct.after || f.after <= f.before || f.after > busy.before
        || f.bytes != 25 || f.checksum != 0xfd1a_4681
    {
        return Err("foreground");
    }

    wait_past(direct)?;
    past_deadline(direct, t.expect("direct-late", COMPLETE, direct.reply[1], REFERENCE, -110, 0)?)?;
    t.expect("direct-retired", POLL, 0, 0, 0, INITIAL)?;

    let poll = t.begin("poll-begin", direct.reply[1])?;
    timely(poll, t.expect("pending", POLL, 0, 0, 0, INITIAL)?)?;
    wait_past(poll)?;
    past_deadline(poll, t.expect("poll-expired", POLL, 0, 0, -110, INITIAL)?)?;
    t.expect("poll-retired", POLL, 0, 0, 0, INITIAL)?;

    let bad = t.begin("bad-begin", poll.reply[1])?;
    timely(bad, t.expect("wrong-word", COMPLETE, bad.reply[1], INITIAL, -74, 0)?)?;
    t.expect("bad-unchanged", POLL, 0, 0, 0, INITIAL)?;

    let io = t.begin("io-begin", bad.reply[1])?;
    timely(io, t.expect("io-fail", FAIL, io.reply[1], 0, -5, 0)?)?;
    t.expect("io-duplicate", FAIL, io.reply[1], 0, -116, 0)?;
    t.expect("io-unchanged", POLL, 0, 0, 0, INITIAL)?;

    let late_io = t.begin("late-fail-begin", io.reply[1])?;
    wait_past(late_io)?;
    past_deadline(late_io, t.expect("late-fail", FAIL, late_io.reply[1], 0, -110, 0)?)?;
    t.expect("late-fail-retired", POLL, 0, 0, 0, INITIAL)?;

    let valid = t.begin("valid-begin", late_io.reply[1])?;
    timely(valid, t.expect("stale", COMPLETE, poll.reply[1], REFERENCE, -116, 0)?)?;
    timely(valid, t.expect("stale-fail", FAIL, io.reply[1], 0, -116, 0)?)?;
    timely(valid, t.expect("stale-unchanged", POLL, 0, 0, 0, INITIAL)?)?;
    timely(valid, t.expect("valid", COMPLETE, valid.reply[1], REFERENCE, 0, 0)?)?;
    t.expect("installed", POLL, 0, 0, 0, REFERENCE)?;
    Ok(())
}

pub(super) fn boot() {
    let mut trace = Trace { calls: [None; CALLS], count: 0, foreground: None };
    let result = run(&mut trace);
    // UART formatting happens after the timed cases so it does not delay completion.
    trace.print();
    match result {
        Ok(()) => uart_write(b"JNOX TEE STORAGE PASS\n"),
        Err(case) => { let _ = writeln!(Uart, "JNOX TEE STORAGE FAIL case={case}"); }
    }
}
