use core::arch::asm;
use core::fmt::{self, Write};

use crate::{
    arch::tee::storage_call,
    tee_media_block::{prepare_config_disk, read_config_sector},
    uart_write,
};

const BEGIN: u64 = 0xc300_4a10;
const COMPLETE: u64 = 0xc300_4a11;
const POLL: u64 = 0xc300_4a12;
const FAIL: u64 = 0xc300_4a13;
const INITIAL: u64 = 0x4346_4731;
const REFERENCE: u32 = 0x4346_4732;
const HZ: u64 = 62_500_000;
const DEADLINE: u64 = 1_250_000;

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
        asm!("isb", "mrs {ticks}, cntpct_el0", "isb", ticks = out(reg) ticks,
             options(nostack, preserves_flags));
    }
    ticks
}

struct Call {
    before: u64,
    after: u64,
    fid: u64,
    arg1: u64,
    arg2: u64,
    reply: [u64; 4],
}

impl Call {
    fn issue(fid: u64, arg1: u64, arg2: u64) -> Self {
        let before = counter();
        let reply = storage_call(fid, arg1, arg2);
        Self {
            before, after: counter(), fid, arg1, arg2, reply,
        }
    }

    fn print(&self, case: &str) {
        let [status, out1, out2, out3] = self.reply;
        let _ = writeln!(Uart,
            "JNOX TEE MEDIA CALL case={case} fid={:#010x} arg1={} arg2={:#x} before={} after={} status={} out1={out1} out2={out2} out3={out3}",
            self.fid, self.arg1, self.arg2, self.before, self.after, status as i64);
    }
}

fn run() -> Result<&'static str, &'static str> {
    let hz: u64;
    unsafe {
        asm!("mrs {hz}, cntfrq_el0", hz = out(reg) hz, options(nomem, nostack, preserves_flags));
    }
    let _ = writeln!(Uart, "JNOX TEE MEDIA CLOCK hz={hz} deadline={DEADLINE}");
    if hz != HZ {
        return Err("clock");
    }
    let prior = Call::issue(POLL, 0, 0);
    if prior.reply != [0, INITIAL, 0, 0] {
        prior.print("prior");
        return Err("prior");
    }
    // Queue setup submits no media request. The driver caches discovery failures.
    let prepared = prepare_config_disk();
    let begin = Call::issue(BEGIN, 0, 0);
    let ticket = begin.reply[1];
    if ticket == 0 || begin.reply != [0, ticket, 0, 0] {
        prior.print("prior");
        begin.print("begin");
        return Err("begin");
    }

    let read_before = counter();
    let read = read_config_sector()
        .map(|sector| u32::from_le_bytes([sector[0], sector[1], sector[2], sector[3]]));
    let read_after = counter();
    // Forward the sector word itself. Only the secure service decides whether to install it.
    let (case, terminal) = match read {
        Ok(word) => ("complete", Call::issue(COMPLETE, ticket, u64::from(word))),
        Err(_) => ("fail", Call::issue(FAIL, ticket, 0)),
    };
    let final_poll = Call::issue(POLL, 0, 0);

    // Keep UART output outside the BEGIN-to-terminal timing interval.
    prior.print("prior");
    begin.print("begin");
    match read {
        Ok(word) => {
            let _ = writeln!(Uart,
                "JNOX TEE MEDIA READ lba=1 before={read_before} after={read_after} status=0 bytes=512 word={word:#010x}");
        }
        Err(status) => {
            let _ = writeln!(Uart,
                "JNOX TEE MEDIA READ lba=1 before={read_before} after={read_after} status={status} bytes=0 word=none");
        }
    }
    terminal.print(case);
    final_poll.print("final");

    let stamps = [
        prior.before, prior.after, begin.before, begin.after, read_before, read_after,
        terminal.before, terminal.after, final_poll.before, final_poll.after,
    ];
    if stamps.windows(2).any(|pair| pair[0] > pair[1]) {
        return Err("clock");
    }
    if prepared.is_err_and(|errno| read != Err(errno)) {
        return Err("prepare");
    }
    let lower_ticks = terminal.before - begin.after;
    let upper_ticks = terminal.after - begin.before;
    let (outcome, status, active): (&str, i64, u64) = match read {
        Err(-110) if prepared.is_ok() && lower_ticks >= DEADLINE => ("secure-timeout", -110, INITIAL),
        _ if upper_ticks >= DEADLINE => return Err("deadline"),
        Err(-110) if prepared.is_ok() => ("transport-timeout", -5, INITIAL),
        Ok(REFERENCE) => ("committed", 0, u64::from(REFERENCE)),
        Ok(_) => ("rejected", -74, INITIAL),
        Err(-5 | -19) => ("fallback", -5, INITIAL),
        Err(_) => return Err("driver"),
    };
    if terminal.reply != [status as u64, 0, 0, 0] {
        return Err(case);
    }
    if final_poll.reply != [0, active, 0, 0] {
        return Err("final");
    }
    Ok(outcome)
}

pub(super) fn boot() {
    match run() {
        Ok(outcome) => {
            let _ = writeln!(Uart, "JNOX TEE MEDIA PASS outcome={outcome}");
        }
        Err(case) => {
            let _ = writeln!(Uart, "JNOX TEE MEDIA FAIL case={case}");
        }
    }
}
