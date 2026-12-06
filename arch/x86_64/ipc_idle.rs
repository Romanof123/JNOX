use super::{hex, raw_trap, response, serial, CALL_UNTIL, RECEIVE, REPLY};
use crate::x86_ticks;
use core::sync::atomic::Ordering;

const CALLS: [(u64, u64); 2] = [(0x201, 0x202), (0x203, 0x204)];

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

fn call(request: u64, budget: u64, expected_status: isize, expected_word: u64) {
    let start = tick();
    let deadline = start.checked_add(budget).unwrap();
    trace(b"BEGIN", &[request, deadline, start]);
    let (status, word, _) = raw_trap(CALL_UNTIL, 1, request, deadline);
    let observed = tick();
    trace(b"RETURN", &[request, status as u64, word, observed]);
    assert_eq!((status, word), (expected_status, expected_word));
    if expected_status == -110 {
        assert_eq!(observed, deadline);
    } else {
        assert!(observed < deadline);
    }
}

fn receive(expected: u64) -> (u64, u64) {
    let (status, token, request) = raw_trap(RECEIVE, 0, 0, 0);
    trace(b"GOT", &[request, token, tick()]);
    assert_eq!((status, request), (0, expected));
    assert_ne!(token, 0);
    (token, request)
}

pub(super) fn exchange(id: usize) {
    let cookie = 0x5440_0000_0000_0000_u64 | id as u64;
    let mut local = 0;
    let address = &raw mut local;
    unsafe { address.write_volatile(cookie) };

    for (withheld, fresh) in CALLS {
        if id == 0 {
            call(withheld, 3, -110, 0);
            call(fresh, 8, 0, response(fresh));
        } else {
            receive(withheld);
            // Enter a second receive while the first caller still awaits a reply.
            let (token, request) = receive(fresh);
            let (status, _, _) = raw_trap(REPLY, token, response(request), 0);
            assert_eq!(status, 0);
        }
    }

    let restored = unsafe { address.read_volatile() };
    trace(b"STACK", &[id as u64, address as u64, restored, tick()]);
    assert_eq!(restored, cookie);
}
