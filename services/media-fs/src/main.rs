#![no_std]
#![no_main]

use core::panic::PanicInfo;
use jnox_native::{block, ipc, media_fs::wire};
use jnox_media_fs::{Disk, Format, Media};

struct Device { sectors: u64 }

fn complete(expected: usize, mut reap: impl FnMut() -> Result<usize, i64>) -> Result<(), i64> {
    for _ in 0..65_536 {
        match reap() {
            Ok(n) if n == expected => return Ok(()),
            Ok(_) => return Err(-5),
            Err(-11) => jnox_native::yield_now().map_err(|e| -i64::from(e))?,
            Err(error) => return Err(error),
        }
    }
    Err(-110)
}

impl Disk for Device {
    fn sectors(&self) -> u64 { self.sectors }
    fn read(&mut self, lba: u64, out: &mut [u8; 512]) -> Result<(), i64> {
        block::submit(lba)?;
        complete(512, || block::reap(out))
    }
    fn flush_supported(&mut self) -> Result<bool, i64> {
        Ok(block::metric(block::Metric::FlushNegotiated)? == 1)
    }
    fn write(&mut self, lba: u64, src: &[u8; 512]) -> Result<(), i64> {
        block::submit_write(lba, src)?;
        complete(512, block::reap_mutation)
    }
    fn flush(&mut self) -> Result<(), i64> {
        block::submit_flush()?;
        complete(0, block::reap_mutation)
    }
}

struct Request { write: bool, path_len: usize, used: usize, amount: usize, high: Option<u32>, received: usize }

struct Session {
    request: Option<Request>,
    path: [u8; 63],
    result: [u8; 512],
    available: usize,
}

impl Session {
    fn reset(&mut self) {
        self.request = None;
        self.available = 0;
    }

    fn handle(&mut self, media: &mut Result<Media<Device>, i64>, writable: bool, word: u64) -> Result<u64, i64> {
        let tag = (word >> 56) as u8;
        let value = word & wire::VALUE_MASK;
        match tag {
            wire::READ | wire::WRITE => {
                self.reset();
                let write = tag == wire::WRITE;
                if write && !writable { return Err(-30); }
                let path_len = (value & 255) as usize;
                let amount = (value >> 8) as usize;
                if path_len > self.path.len() { return Err(-36); }
                if path_len == 0 || amount == 0 || amount > self.result.len() { return Err(-22); }
                self.request = Some(Request { write, path_len, used: 0, amount, high: None, received: 0 });
            }
            wire::PATH => {
                let req = self.request.as_mut().ok_or(-22i64)?;
                let n = (req.path_len - req.used).min(wire::WIDTH);
                let bytes = value.to_le_bytes();
                if n == 0 || bytes[n..].iter().any(|&b| b != 0) { return Err(-22); }
                self.path[req.used..req.used + n].copy_from_slice(&bytes[..n]);
                req.used += n;
            }
            wire::OFFSET_HIGH => {
                let req = self.request.as_mut().ok_or(-22i64)?;
                if req.used != req.path_len || req.high.is_some() { return Err(-22); }
                req.high = Some(u32::try_from(value).map_err(|_| -22i64)?);
            }
            wire::DATA => {
                let req = self.request.as_mut().ok_or(-22i64)?;
                if !req.write || req.high.is_none() { return Err(-22); }
                let n = (req.amount - req.received).min(wire::WIDTH);
                let bytes = value.to_le_bytes();
                if n == 0 || bytes[n..].iter().any(|&b| b != 0) { return Err(-22); }
                self.result[req.received..req.received + n].copy_from_slice(&bytes[..n]);
                req.received += n;
            }
            wire::EXECUTE => {
                let req = self.request.take().ok_or(-22i64)?;
                let high = req.high.ok_or(-22i64)?;
                let low = u32::try_from(value).map_err(|_| -22i64)?;
                let offset = u64::from(high) << 32 | u64::from(low);
                let volume = media.as_mut().map_err(|e| *e)?;
                let path = &self.path[..req.path_len];
                if req.write {
                    if req.received != req.amount { return Err(-22); }
                    return volume.write_at(path, offset, &self.result[..req.amount]).map(|n| n as u64);
                }
                let (size, n) = volume.read_at(path, offset, &mut self.result[..req.amount])?;
                self.available = n;
                return Ok(size << 10 | n as u64);
            }
            wire::FETCH if value < self.available as u64 => {
                let start = value as usize;
                let n = (self.available - start).min(wire::WIDTH);
                let mut bytes = [0u8; 8];
                bytes[..n].copy_from_slice(&self.result[start..start + n]);
                return Ok(u64::from_le_bytes(bytes));
            }
            _ => return Err(-22),
        }
        Ok(0)
    }
}

#[no_mangle]
pub unsafe extern "C" fn main(argc: i32, argv: *const *const u8) -> i32 {
    if argc != 2 || argv.is_null() { return 124; }
    let arg = unsafe { *argv.add(1) };
    if arg.is_null() { return 124; }
    let Some(n) = (0..=8).find(|&i| unsafe { *arg.add(i) } == 0) else { return 124; };
    let role = unsafe { core::slice::from_raw_parts(arg, n) };
    let writer = role.strip_prefix(b"rw-");
    let Ok(format) = Format::from_name(writer.unwrap_or(role)) else { return 124; };
    let mut media = block::capacity().and_then(|sectors| {
        if writer.is_some() { Media::mount_writable(Device { sectors }, format) }
        else { Media::mount(Device { sectors }, format) }
    });
    let mut session = Session { request: None, path: [0; 63], result: [0; 512], available: 0 };
    loop {
        let Ok((token, word)) = ipc::receive() else { return 124; };
        let reply = match session.handle(&mut media, writer.is_some(), word) {
            Ok(value) => value,
            Err(e) => { session.reset(); e as u64 }
        };
        if let Err(e) = ipc::reply(token, reply) {
            session.reset();
            if e != -116 { return 124; }
        }
    }
}

#[panic_handler]
fn panic(_: &PanicInfo<'_>) -> ! { jnox_native::exit(125) }
