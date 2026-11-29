use core::fmt::{self, Write};
use jnox_native::policy_audit as audit;
use super::{ipc, report, response, BETA_REQUEST};

struct Line { bytes: [u8; 120], len: usize }

impl Write for Line {
    fn write_str(&mut self, text: &str) -> fmt::Result {
        let end = self.len + text.len();
        self.bytes.get_mut(self.len..end).ok_or(fmt::Error)?.copy_from_slice(text.as_bytes());
        self.len = end;
        Ok(())
    }
}

fn show(args: fmt::Arguments<'_>) {
    let mut line = Line { bytes: [0; 120], len: 0 };
    writeln!(line, "{args}").unwrap();
    report(&line.bytes[..line.len]);
}

fn expect_no_observer() {
    assert_eq!(audit::status(), Err(-13));
    assert_eq!(audit::package_identity(), Err(-13));
    assert_eq!(audit::counters(), Err(-13));
    assert_eq!(audit::denial(1), Err(-13));
}

#[cfg(feature = "alpha")]
#[no_mangle]
pub extern "C" fn main(_: i32, _: *const *const u8) -> i32 {
    // Highest-priority slot exits before beta starts. No service is needed here.
    expect_no_observer();
    for i in 0..6 {
        assert_eq!(ipc::call(1, 0xa001 + i, u64::MAX), Err(-13));
    }
    report(b"POLICY alpha observer EACCES; peer denials 6\n");
    0
}

#[cfg(feature = "beta")]
#[no_mangle]
pub extern "C" fn main(_: i32, _: *const *const u8) -> i32 {
    for i in 0..5 {
        assert_eq!(ipc::call(0, 0xb001 + i, u64::MAX), Err(-13));
    }
    report(b"POLICY beta peer denials 5\n");
    match audit::status().unwrap() {
        audit::Policy::Active { generation, route_masks: [a,b,c] } => {
            show(format_args!("POLICY active {generation} {a} {b} {c}"));
        }
        audit::Policy::Restricted { reason } => show(format_args!("POLICY restricted {reason}")),
    }
    let mut identity = Line { bytes: [0; 120], len: 0 };
    identity.write_str("POLICY identity ").unwrap();
    for byte in audit::package_identity().unwrap() { write!(identity, "{byte:02x}").unwrap(); }
    identity.write_char('\n').unwrap();
    report(&identity.bytes[..identity.len]);

    let counts = audit::counters().unwrap();
    show(format_args!("POLICY counters {} {} {} {}", counts.capacity, counts.oldest, counts.newest, counts.lost));
    assert_eq!(audit::denial(3), Err(-2));
    assert_eq!(audit::denial(12), Err(-2));
    for seq in 4..=11 {
        let event = audit::denial(seq).unwrap();
        show(format_args!("POLICY event {} {} {} {}", event.sequence, event.caller, event.target, event.operation));
    }
    assert_eq!(counts, audit::counters().unwrap());
    match ipc::call(2, BETA_REQUEST, u64::MAX) {
        Ok(word) if word == response(BETA_REQUEST) => report(b"POLICY beta echo REPLY\n"),
        Err(-13) => report(b"POLICY beta echo EACCES\n"),
        _ => panic!("unexpected service outcome"),
    }
    let after = audit::counters().unwrap();
    show(format_args!("POLICY after {} {} {}", after.oldest, after.newest, after.lost));
    0
}

#[cfg(feature = "echo")]
#[no_mangle]
pub extern "C" fn main(_: i32, _: *const *const u8) -> i32 {
    expect_no_observer();
    report(b"POLICY echo observer EACCES\n");
    loop {
        let (token, word) = ipc::receive().unwrap();
        assert_eq!(word, BETA_REQUEST);
        report(b"POLICY echo received beta\n");
        ipc::reply(token, response(word)).unwrap();
    }
}
