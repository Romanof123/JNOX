//! Operator observations for the three-slot externally provisioned IPC profile.
use core::arch::asm;

fn query(selector: u64, sequence: u64) -> Result<[u64; 4], i64> {
    let status: i64;
    let (a, b, c, d): (u64, u64, u64, u64);
    unsafe {
        asm!("svc #0x4a01", in("x8") 213u64,
            inlateout("x0") selector => status, inlateout("x1") sequence => a,
            lateout("x2") b, lateout("x3") c, lateout("x4") d, options(nostack));
    }
    if status < 0 { Err(status) } else { Ok([a, b, c, d]) }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Policy {
    Active { generation: u64, route_masks: [u8; 3] },
    Restricted { reason: u64 },
}

pub fn status() -> Result<Policy, i64> {
    let [reason, generation, routes, _] = query(0, 0)?;
    if reason != 0 { return Ok(Policy::Restricted { reason }); }
    let [a, b, c, ..] = routes.to_le_bytes();
    Ok(Policy::Active { generation, route_masks: [a, b, c] })
}

pub fn package_identity() -> Result<[u8; 32], i64> {
    let mut identity = [0u8; 32];
    for (bytes, word) in identity.chunks_exact_mut(8).zip(query(1, 0)?) {
        bytes.copy_from_slice(&word.to_le_bytes());
    }
    Ok(identity)
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Counters {
    pub capacity: u64,
    pub oldest: u64,
    pub newest: u64,
    pub lost: u64,
}

pub fn counters() -> Result<Counters, i64> {
    let [capacity, oldest, newest, lost] = query(2, 0)?;
    Ok(Counters { capacity, oldest, newest, lost })
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Denial {
    pub sequence: u64,
    pub caller: u64,
    pub target: u64,
    pub operation: u64,
}

/// An event can be evicted between a counters query and this read (ENOENT).
pub fn denial(sequence: u64) -> Result<Denial, i64> {
    let [sequence, caller, target, operation] = query(3, sequence)?;
    Ok(Denial { sequence, caller, target, operation })
}
