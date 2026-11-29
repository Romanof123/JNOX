//! Single-sector I/O for the native package's designated block-device owner.
use core::arch::asm;

pub const SECTOR_BYTES: usize = 512;
const EIO: i64 = -5;

fn call(operation: u64, a: u64, b: u64) -> Result<u64, i64> {
    let status: i64;
    // Submit and reap may copy borrowed sector bytes during this call.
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
    enqueue(1, lba, 0)
}

/// Copy one completed sector and return its byte count, or -EAGAIN (-11) while pending.
pub fn reap(sector: &mut [u8; SECTOR_BYTES]) -> Result<usize, i64> {
    let length = call(2, sector.as_mut_ptr() as u64, SECTOR_BYTES as u64)?;
    if length == SECTOR_BYTES as u64 { Ok(length as usize) } else { Err(EIO) }
}

fn enqueue(operation: u64, a: u64, b: u64) -> Result<(), i64> {
    if call(operation, a, b)? == 0 { Ok(()) } else { Err(EIO) }
}

/// Queue one write. The kernel copies the entire sector before returning.
/// A caller without the package's write grant receives -EACCES (-13).
pub fn submit_write(lba: u64, sector: &[u8; SECTOR_BYTES]) -> Result<(), i64> {
    enqueue(4, lba, sector.as_ptr() as u64)
}

/// Queue a device flush after reaping the preceding request. A writer on a
/// device without negotiated FLUSH support receives -EOPNOTSUPP (-95).
pub fn submit_flush() -> Result<(), i64> {
    enqueue(5, 0, 0)
}

/// Reap the pending write (512 bytes) or flush (0 bytes).
/// While the device is still working, the kernel returns -EAGAIN (-11).
pub fn reap_mutation() -> Result<usize, i64> {
    let length = call(6, 0, 0)?;
    if length == 0 || length == SECTOR_BYTES as u64 { Ok(length as usize) } else { Err(EIO) }
}

#[derive(Clone, Copy)]
#[repr(u64)]
pub enum Metric {
    Submitted = 0,
    Completed = 1,
    LastUsedId = 2,
    LastUsedLength = 3,
    LastStatus = 4,
    /// One when the writer negotiated the virtio FLUSH feature.
    FlushNegotiated = 5,
}

/// Read a driver observation. Submitted and Completed are wrapping u16 counts.
pub fn metric(field: Metric) -> Result<u64, i64> {
    call(3, field as u64, 0)
}
