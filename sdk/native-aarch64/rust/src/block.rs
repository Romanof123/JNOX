//! Read-only sectors for the native package's designated block-device owner.
use core::arch::asm;

pub const SECTOR_BYTES: usize = 512;
const EIO: i64 = -5;

fn call(operation: u64, a: u64, b: u64) -> Result<u64, i64> {
    let status: i64;
    // Reap may synchronously copy into the borrowed sector. Allow memory effects.
    unsafe {
        asm!("svc #0x4a01", in("x8") 212u64, inlateout("x0") operation => status,
             inlateout("x1") a => _, inlateout("x2") b => _, options(nostack));
    }
    if status < 0 { Err(status) } else { Ok(status as u64) }
}

/// Device capacity in 512-byte sectors. Errors carry the signed native status.
pub fn capacity() -> Result<u64, i64> {
    match call(0, 0, 0)? {
        0 => Err(EIO),
        sectors => Ok(sectors),
    }
}

/// Queue one sector read. The owner may have one outstanding request.
pub fn submit(lba: u64) -> Result<(), i64> {
    if call(1, lba, 0)? == 0 { Ok(()) } else { Err(EIO) }
}

/// Copy one completed sector and return its byte count, or -EAGAIN (-11) while pending.
pub fn reap(sector: &mut [u8; SECTOR_BYTES]) -> Result<usize, i64> {
    let length = call(2, sector.as_mut_ptr() as u64, SECTOR_BYTES as u64)?;
    if length == SECTOR_BYTES as u64 { Ok(length as usize) } else { Err(EIO) }
}

#[derive(Clone, Copy)]
#[repr(u64)]
pub enum Metric {
    Submitted = 0,
    Completed = 1,
    LastUsedId = 2,
    LastUsedLength = 3,
    LastStatus = 4,
}

/// Read a driver observation. Submitted and Completed are wrapping u16 counts.
pub fn metric(field: Metric) -> Result<u64, i64> {
    call(3, field as u64, 0)
}
