//! Modern virtio-blk on single-CPU QEMU virt. Only the configured native slot
//! can submit or take data. The kernel's non-cacheable, identity-mapped memory
//! holds one permanent request. No EL0 address is exposed to the device.
use core::{arch::asm, mem, ptr};
use crate::native_el0_mmu;

#[allow(dead_code)]
#[path = "native_virtio_reset.rs"]
mod reset_protocol;

pub(super) const OWNER: usize = (env!("JNOX_NATIVE_BLOCK_READ_OWNER").as_bytes()[0] - b'0') as usize;
const MMIO: usize = 0x0a00_0000;
const QSIZE: usize = 8;
const SECTOR: usize = 512;
const ACK_DRIVER: u32 = 3;
const FEATURES_OK: u32 = 8;
const READY: u32 = ACK_DRIVER | FEATURES_OK | 4;
const READ_ONLY: u32 = 1 << 5;

#[derive(Copy, Clone)]
#[repr(C)]
struct Descriptor { address: u64, length: u32, flags: u16, next: u16 }
#[derive(Copy, Clone)]
#[repr(C)]
struct Completion { id: u32, length: u32 }
#[repr(C)]
struct Request { operation: u32, reserved: u32, sector: u64 }
#[repr(C, align(4096))]
struct Queue {
    desc: [Descriptor; QSIZE],
    avail_flags: u16, avail_idx: u16, available: [u16; QSIZE],
    used_flags: u16, used_idx: u16, used: [Completion; QSIZE],
    header: Request, data: [u8; SECTOR], status: u8,
}
const _: () = assert!(mem::size_of::<Descriptor>() == 16 && mem::size_of::<Request>() == 16
    && mem::offset_of!(Queue, used_flags) % 4 == 0);
static mut DMA: Queue = unsafe { mem::zeroed() };

#[derive(Copy, Clone)]
struct Transport(usize);
impl Transport {
    fn read(self, reg: usize) -> u32 { unsafe { ((self.0 + reg) as *const u32).read_volatile() } }
    fn write(self, reg: usize, value: u32) { unsafe { ((self.0 + reg) as *mut u32).write_volatile(value) } }
    fn address(self, reg: usize, addr: usize) {
        self.write(reg, addr as u32);
        self.write(reg + 4, (addr >> 32) as u32);
    }
    fn find() -> Result<Self, i32> {
        let mut found = None;
        for addr in (MMIO..MMIO + 0x4000).step_by(0x200) {
            let t = Self(addr);
            if t.read(0) == 0x7472_6976 && t.read(4) == 2 && t.read(8) == 2 {
                if found.replace(t).is_some() { return Err(-19); }
            }
        }
        found.ok_or(-19)
    }
    fn capacity(self) -> Result<u64, i32> {
        for _ in 0..4 {
            let generation = self.read(0xfc);
            fence();
            let low = self.read(0x100);
            let high = self.read(0x104);
            fence();
            if self.read(0xfc) == generation {
                let count = u64::from(low) | u64::from(high) << 32;
                if count == 0 { return Err(-19); }
                if count > i64::MAX as u64 { return Err(-75); }
                return Ok(count);
            }
        }
        Err(-5)
    }
    fn configure(mut self) -> Result<u64, i32> {
        reset_protocol::reset(&mut self, || {})?;
        self.write(0x70, 1);
        self.write(0x70, ACK_DRIVER);
        for (bank, feature, error) in [(0, READ_ONLY, -30), (1, 1, -19)] {
            self.write(0x14, bank);
            fence();
            if self.read(0x10) & feature != feature { return Err(error); }
            self.write(0x24, bank);
            self.write(0x20, feature);
        }
        self.write(0x70, ACK_DRIVER | FEATURES_OK);
        if self.read(0x70) != (ACK_DRIVER | FEATURES_OK) { return Err(-5); }
        let sectors = self.capacity()?;
        self.write(0x30, 0);
        if self.read(0x44) != 0 || self.read(0x34) < QSIZE as u32 { return Err(-5); }
        let q = &raw mut DMA;
        unsafe {
            let descriptor = |address: usize, length, flags, next| Descriptor { address: address as u64, length, flags, next };
            let chain = [
                descriptor((&raw const (*q).header) as usize, 16, 1, 1),
                descriptor((&raw mut (*q).data) as usize, SECTOR as u32, 3, 2),
                descriptor((&raw mut (*q).status) as usize, 1, 2, 0),
            ];
            for (index, entry) in chain.into_iter().enumerate() { (&raw mut (*q).desc[index]).write_volatile(entry); }
            (&raw mut (*q).avail_flags).write_volatile(1); // poll, no interrupt requested
            fence();
            self.write(0x38, QSIZE as u32);
            self.address(0x80, (&raw mut (*q).desc) as usize);
            self.address(0x90, (&raw mut (*q).avail_flags) as usize);
            self.address(0xa0, (&raw mut (*q).used_flags) as usize);
        }
        self.write(0x44, 1);
        if self.read(0x44) != 1 { return Err(-5); }
        self.write(0x70, READY);
        if self.read(0x70) != READY { return Err(-5); }
        Ok(sectors)
    }
}

fn fence() { unsafe { asm!("dmb sy", options(nostack, preserves_flags)) } }
impl reset_protocol::ResetIo for Transport {
    fn request_reset(&mut self) { self.write(0x70, 0); }
    fn status(&mut self) -> u32 { self.read(0x70) }
    fn select(&mut self, queue: u32) { self.write(0x30, queue); }
    fn ready(&mut self) -> u32 { self.read(0x44) }
    fn fence(&mut self) { fence(); }
}

struct Driver {
    device: Option<Transport>, error: Option<i32>, sectors: u64, started: Option<u64>,
    submitted: u16, taken: u16, last: Completion, status: u8,
}
static mut DRIVER: Driver = Driver { device: None, error: None, sectors: 0, started: None,
    submitted: 0, taken: 0, last: Completion { id: 0, length: 0 }, status: 0xff };

impl Driver {
    fn device(&mut self) -> Result<Transport, i32> {
        if let Some(error) = self.error { return Err(error); }
        if let Some(t) = self.device {
            if t.read(0x70) != READY || t.capacity()? != self.sectors { return Err(-5); }
            return Ok(t);
        }
        let t = Transport::find()?;
        self.device = Some(t);
        self.sectors = t.configure()?;
        Ok(t)
    }
    fn submit(&mut self, t: Transport, sector: u64) -> Result<i64, i32> {
        if sector >= self.sectors { return Err(-34); }
        if self.started.is_some() { return Err(-16); }
        let q = &raw mut DMA;
        unsafe {
            (&raw mut (*q).header).write_volatile(Request { operation: 0, reserved: 0, sector });
            (&raw mut (*q).status).write_volatile(0xff);
            (&raw mut (*q).available[self.submitted as usize % QSIZE]).write_volatile(0);
            fence();
            self.submitted = self.submitted.wrapping_add(1);
            (&raw mut (*q).avail_idx).write_volatile(self.submitted);
        }
        fence();
        self.started = Some(super::counter());
        t.write(0x50, 0);
        Ok(0)
    }
    fn reap(&mut self, t: Transport, address: usize, length: u64) -> Result<i64, i32> {
        if length != SECTOR as u64 { return Err(-22); }
        if !native_el0_mmu::user_range(address, SECTOR, true) { return Err(-14); }
        let start = self.started.ok_or(-61)?;
        let q = &raw mut DMA;
        let completed = unsafe { (&raw const (*q).used_idx).read_volatile() };
        if completed == self.taken {
            let timeout = unsafe { super::CLOCK_DOMAIN.1 };
            return Err(if super::counter().wrapping_sub(start) >= timeout { -110 } else { -11 });
        }
        if completed != self.submitted { return Err(-5); }
        fence();
        let entry = unsafe { (&raw const (*q).used[self.taken as usize % QSIZE]).read_volatile() };
        let status = unsafe { (&raw const (*q).status).read_volatile() };
        if entry.id != 0 || entry.length != SECTOR as u32 + 1 || status != 0 { return Err(-5); }
        let data = unsafe { ptr::read_volatile(&raw const (*q).data) };
        if !native_el0_mmu::copy_to_user(address, &data) { return Err(-14); }
        self.last = entry;
        self.status = status;
        self.taken = completed;
        self.started = None;
        let isr = t.read(0x60) & 3;
        if isr != 0 { t.write(0x64, isr); }
        Ok(SECTOR as i64)
    }
    fn operation(&mut self, op: u64, a: u64, b: u64) -> Result<i64, i32> {
        let t = self.device()?;
        match (op, a, b) {
            (0, 0, 0) => Ok(self.sectors as i64),
            (1, sector, 0) => self.submit(t, sector),
            (2, addr, len) => self.reap(t, addr as usize, len),
            (3, field, 0) => Ok(match field {
                0 => i64::from(self.submitted), 1 => i64::from(self.taken),
                2 => i64::from(self.last.id), 3 => i64::from(self.last.length),
                4 => i64::from(self.status), _ => return Err(-22),
            }),
            _ => Err(-22),
        }
    }
}

pub(super) fn call(pid: usize, op: u64, a: u64, b: u64) -> i64 {
    if pid != OWNER { return -13; }
    // Only the boot CPU enters this SVC, with IRQs masked.
    let driver = unsafe { &mut *(&raw mut DRIVER) };
    match driver.operation(op, a, b) {
        Ok(value) => value,
        Err(error) => {
            if matches!(error, -5 | -19 | -30 | -75 | -110) { driver.error = Some(error); }
            i64::from(error)
        }
    }
}

pub(super) fn retire() {
    let driver = unsafe { &mut *(&raw mut DRIVER) };
    driver.error = Some(-13);
    if let Some(mut device) = driver.device {
        if reset_protocol::reset(&mut device, || {}).is_err() { driver.error = Some(-5); }
    }
    // The queue stays permanently allocated and closed even after reset failure.
}
