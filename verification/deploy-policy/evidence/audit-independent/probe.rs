use super::{ipc, report, response, ALPHA_REQUEST};
use jnox_native::policy_audit as audit;

#[cfg(any(feature = "beta", feature = "echo"))]
fn unauthorized() {
    assert_eq!(audit::status(), Err(-13));
    assert_eq!(audit::package_identity(), Err(-13));
    assert_eq!(audit::counters(), Err(-13));
    assert_eq!(audit::denial(1), Err(-13));
}

#[cfg(feature = "beta")]
#[no_mangle]
pub extern "C" fn main(_: i32, _: *const *const u8) -> i32 {
    unauthorized();
    for _ in 0..7 {
        assert_eq!(ipc::call(0, 100, u64::MAX), Err(-13));
    }
    report(b"POLICY beta done\n");
    0
}

#[cfg(feature = "alpha")]
#[no_mangle]
pub extern "C" fn main(_: i32, _: *const *const u8) -> i32 {
    let policy = audit::status().unwrap();
    let permitted = match policy {
        audit::Policy::Active { generation: 37, route_masks: [4,0,0] } => true,
        audit::Policy::Active { generation: 38, route_masks: [0,0,0] } => false,
        audit::Policy::Restricted { reason: 1 } => false,
        _ => panic!("policy")
    };
    match policy {
        audit::Policy::Active { generation: 37, .. } => report(b"POLICY active 37\n"),
        audit::Policy::Active { generation: 38, .. } => report(b"POLICY active 38\n"),
        _ => report(b"POLICY restricted 1\n"),
    }
    let id = audit::package_identity().unwrap();
    let mut line = *b"POLICY id 0000000000000000000000000000000000000000000000000000000000000000\n";
    let hex = b"0123456789abcdef";
    for (i,b) in id.iter().enumerate() {
        line[10+2*i] = hex[(b>>4) as usize];
        line[11+2*i] = hex[(b&15) as usize];
    }
    report(&line);
    if permitted {
        assert_eq!(ipc::call(2, ALPHA_REQUEST, u64::MAX), Ok(response(ALPHA_REQUEST)));
        report(b"POLICY alpha early reply\n");
    }
    for _ in 0..6 {
        assert_eq!(ipc::call(1, 101, u64::MAX), Err(-13));
    }
    let counts = audit::counters().unwrap();
    assert_eq!((counts.capacity, counts.oldest, counts.newest, counts.lost), (8,6,13,5));
    for _ in 0..2 {
        for seq in 1..=5 { assert_eq!(audit::denial(seq), Err(-2)); }
        assert_eq!(audit::denial(14), Err(-2));
        for seq in 6..=13 {
            let e = audit::denial(seq).unwrap();
            let (actor, target) = if seq <= 7 { (1,0) } else { (0,1) };
            assert_eq!((e.sequence,e.caller,e.target,e.operation),(seq,actor,target,21));
        }
        assert_eq!(counts,audit::counters().unwrap());
        assert_eq!(policy,audit::status().unwrap());
        assert_eq!(id,audit::package_identity().unwrap());
    }
    if permitted {
        assert_eq!(ipc::call(2, ALPHA_REQUEST, u64::MAX), Ok(response(ALPHA_REQUEST)));
        assert_eq!(counts,audit::counters().unwrap());
        report(b"POLICY alpha late reply\n");
    } else {
        assert_eq!(ipc::call(2, ALPHA_REQUEST,u64::MAX),Err(-13));
        let c = audit::counters().unwrap();
        assert_eq!((c.oldest,c.newest,c.lost),(7,14,6));
        let e = audit::denial(14).unwrap();
        assert_eq!((e.sequence,e.caller,e.target,e.operation),(14,0,2,21));
        report(b"POLICY alpha late deny\n");
    }
    report(b"POLICY verified\n");
    0
}

#[cfg(feature = "echo")]
#[no_mangle]
pub extern "C" fn main(_: i32, _: *const *const u8) -> i32 {
    unauthorized();
    report(b"POLICY echo observer denied\n");
    loop {
        let (token,word) = ipc::receive().unwrap();
        assert_eq!(word, ALPHA_REQUEST);
        report(b"POLICY echo handled\n");
        ipc::reply(token,response(word)).unwrap();
    }
}
