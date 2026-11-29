#![no_std]
#![no_main]

use core::panic::PanicInfo;
use jnox_native::{block, ipc, safety_volume::{wire, MAX_FILE, MAX_PATH}};
use jnox_safety_volume::{Block, Volume};

struct Device {
    #[cfg(feature = "cut-test")]
    stop_at_flush: u8,
    #[cfg(feature = "cut-test")]
    completed_flushes: u8,
}

fn complete(mut reap: impl FnMut() -> Result<usize, i64>, expected: usize) -> Result<(), i64> {
    for _ in 0..65_536 {
        match reap() {
            Ok(n) if n == expected => return Ok(()),
            Ok(_) => return Err(-5),
            Err(-11) => jnox_native::yield_now().map_err(|e| -i64::from(e))?,
            Err(e) => return Err(e),
        }
    }
    Err(-110)
}

impl Block for Device {
    fn capacity(&mut self) -> Result<u64, i64> { block::capacity() }

    fn flush_supported(&mut self) -> Result<bool, i64> {
        Ok(block::metric(block::Metric::FlushNegotiated)? == 1)
    }

    fn read(&mut self, lba: u64, out: &mut [u8; 512]) -> Result<(), i64> {
        block::submit(lba)?;
        complete(|| block::reap(out), 512)
    }

    fn write(&mut self, lba: u64, src: &[u8; 512]) -> Result<(), i64> {
        block::submit_write(lba, src)?;
        complete(block::reap_mutation, 512)
    }

    fn flush(&mut self) -> Result<(), i64> {
        block::submit_flush()?;
        complete(block::reap_mutation, 0)?;
        #[cfg(feature = "cut-test")]
        if self.stop_at_flush != 0 {
            self.completed_flushes += 1;
            if self.completed_flushes != self.stop_at_flush { return Ok(()); }
            extern "C" { fn write(fd: i32, data: *const u8, len: usize) -> isize; }
            let mark: &[u8] = if self.stop_at_flush == 2 {
                b"SAFE CUT COMMIT_A_FLUSHED\n"
            } else {
                b"SAFE CUT DATA_FLUSHED\n"
            };
            if unsafe { write(1, mark.as_ptr(), mark.len()) } != mark.len() as isize { return Err(-5); }
            // Diagnostic builds stop exactly between the verified flush and
            // commit submission until the verifier terminates this VM.
            loop { let _ = jnox_native::yield_now(); }
        }
        Ok(())
    }
}

struct Request {
    replace: bool,
    path_len: usize,
    file_len: usize,
    path_used: usize,
    file_used: usize,
}

/// One stream, isolated by the package's sole incoming 0 -> 1 IPC route.
/// A fresh BEGIN discards any previously incomplete request or cached reply.
struct Session {
    request: Option<Request>,
    generation: Option<u64>,
    available: usize,
    path: [u8; MAX_PATH],
    bytes: [u8; MAX_FILE],
}

fn append(buffer: &mut [u8], used: &mut usize, arg: u64) -> Result<(), i64> {
    let n = (buffer.len() - *used).min(wire::WIDTH);
    let word = arg.to_le_bytes();
    if n == 0 || word[n..].iter().any(|&b| b != 0) { return Err(-22); }
    buffer[*used..*used + n].copy_from_slice(&word[..n]);
    *used += n;
    Ok(())
}

impl Session {
    fn reset(&mut self) {
        self.request = None;
        self.generation = None;
        self.available = 0;
    }

    fn step(&mut self, volume: &mut Result<Volume<Device>, i64>, may_write: bool, word: u64) -> Result<u64, i64> {
        let tag = (word >> 56) as u8;
        let arg = word & wire::VALUE_MASK;
        match tag {
            wire::READ | wire::REPLACE => {
                self.reset();
                let replace = tag == wire::REPLACE;
                if replace && !may_write { return Err(-13); }
                let path_len = (arg & 255) as usize;
                let file_len = (arg >> 8) as usize;
                if path_len == 0 { return Err(-2); }
                if path_len > MAX_PATH { return Err(-36); }
                if file_len > MAX_FILE { return Err(-27); }
                if !replace && file_len != 0 { return Err(-22); }
                self.request = Some(Request { replace, path_len, file_len, path_used: 0, file_used: 0 });
            }
            wire::PATH | wire::DATA => {
                let req = self.request.as_mut().ok_or(-22i64)?;
                if tag == wire::PATH {
                    append(&mut self.path[..req.path_len], &mut req.path_used, arg)?;
                } else {
                    if !req.replace || req.path_used != req.path_len { return Err(-22); }
                    append(&mut self.bytes[..req.file_len], &mut req.file_used, arg)?;
                }
            }
            wire::EXECUTE if arg == 0 => {
                let req = self.request.take().ok_or(-22i64)?;
                if req.path_len != req.path_used || req.file_len != req.file_used { return Err(-22); }
                let volume = volume.as_mut().map_err(|e| *e)?;
                let path = &self.path[..req.path_len];
                let (gen, length) = if req.replace {
                    (volume.replace(path, &self.bytes[..req.file_len])?, 0)
                } else {
                    volume.read(path, &mut self.bytes)?
                };
                self.generation = Some(gen);
                self.available = length;
                return Ok(length as u64);
            }
            wire::GENERATION_LOW | wire::GENERATION_HIGH if arg == 0 => {
                let generation = self.generation.ok_or(-22i64)?;
                return Ok(if tag == wire::GENERATION_LOW { generation & 0xffff_ffff } else { generation >> 32 });
            }
            wire::FETCH if arg < self.available as u64 => {
                let start = arg as usize;
                let n = (self.available - start).min(wire::WIDTH);
                let mut result = [0u8; 8];
                result[..n].copy_from_slice(&self.bytes[start..start + n]);
                return Ok(u64::from_le_bytes(result));
            }
            _ => return Err(-22),
        }
        Ok(0)
    }
}

#[no_mangle]
pub unsafe extern "C" fn main(argc: i32, argv: *const *const u8) -> i32 {
    if argc != 2 || argv.is_null() { return 124; }
    let role = unsafe { *argv.add(1) };
    if role.is_null() { return 124; }
    let Some(len) = (0..=3).find(|&i| unsafe { *role.add(i) } == 0) else { return 124; };
    let role = unsafe { core::slice::from_raw_parts(role, len) };
    let may_write = match role {
        b"rw" => true,
        b"ro" => false,
        #[cfg(feature = "cut-test")]
        b"cut" | b"c2" => true,
        _ => return 124,
    };
    let mut volume = Volume::mount(Device {
        #[cfg(feature = "cut-test")]
        stop_at_flush: match role { b"cut" => 1, b"c2" => 2, _ => 0 },
        #[cfg(feature = "cut-test")]
        completed_flushes: 0,
    });
    let mut session = Session { request: None, generation: None, available: 0, path: [0; MAX_PATH], bytes: [0; MAX_FILE] };
    loop {
        let Ok((token, word)) = ipc::receive() else { return 124; };
        let response = match session.step(&mut volume, may_write, word) {
            Ok(result) => result,
            Err(error) => { session.reset(); error as u64 }
        };
        if let Err(error) = ipc::reply(token, response) {
            session.reset();
            if error != -116 { return 124; }
        }
    }
}

#[panic_handler]
fn panic(_: &PanicInfo<'_>) -> ! { jnox_native::exit(125) }
