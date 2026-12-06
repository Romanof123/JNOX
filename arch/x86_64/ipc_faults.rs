use super::{hex, raw_trap, response, serial, CALL_UNTIL, RECEIVE, REPLY};
use crate::x86_ticks;
use core::arch::asm;
use core::sync::atomic::Ordering;

const EARLY: u64 = 0x101;
const WITHHELD: u64 = 0x102;
const FRESH: u64 = 0x103;
const LOST: u64 = 0x104;
const TIMEOUT_TICKS: u64 = 3;

fn tick() -> u64 {
    x86_ticks.load(Ordering::Relaxed)
}

fn trace(event: &[u8], values: &[u64]) {
    serial(event);
    for &value in values {
        serial(b" ");
        hex(value as usize);
    }
    serial(b"\n");
}

fn client() {
    for request in [EARLY, WITHHELD, FRESH, LOST] {
        let start = tick();
        let budget = if request == WITHHELD { TIMEOUT_TICKS } else { 16 };
        let deadline = start.checked_add(budget).unwrap();
        trace(b"BEGIN", &[request, deadline, start]);
        let (status, word, _) = raw_trap(CALL_UNTIL, 1, request, deadline);
        let observed = tick();
        trace(b"RETURN", &[request, status as u64, word, observed]);
        match request {
            WITHHELD => {
                assert_eq!((status, word), (-110, 0));
                assert!(observed >= deadline);
            }
            LOST => {
                assert_eq!((status, word), (-32, 0));
                assert!(observed < deadline);
            }
            _ => {
                assert_eq!((status, word), (0, response(request)));
                assert!(observed < deadline);
            }
        }
    }
}

fn server() {
    for expected in [EARLY, WITHHELD, FRESH, LOST] {
        let (status, token, request) = raw_trap(RECEIVE, 0, 0, 0);
        let received = tick();
        trace(b"GOT", &[request, token, received]);
        assert_eq!((status, request), (0, expected));
        assert_ne!(token, 0);
        if request == LOST {
            trace(b"DROP", &[token, tick()]);
            return; // The normal task wrapper exits while this call is outstanding.
        }
        if request == WITHHELD {
            // Stay asleep in the server's own context through the deadline.
            // Only a delivered IRQ0 advances this clock. Wait one extra tick
            // so the attempted reply is strictly later than the deadline.
            let earliest_reply = received.checked_add(TIMEOUT_TICKS + 1).unwrap();
            while tick() < earliest_reply {
                unsafe { asm!("sti", "hlt", "cli", options(nostack)) }
            }
        }
        let (status, _, _) = raw_trap(REPLY, token, response(request), 0);
        if request == WITHHELD {
            trace(b"STALE", &[token, status as u64, tick()]);
            assert_eq!(status, -116);
        } else {
            assert_eq!(status, 0);
        }
    }
}

pub(super) fn exchange(id: usize) {
    match id {
        0 => client(),
        1 => server(),
        _ => unreachable!(),
    }
}
