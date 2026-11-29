//! Named, bounded reads and atomic whole-file replacement over native IPC.
//! The two-slot reference package routes one single-threaded client to its broker.
use crate::ipc;

pub const MAX_FILE: usize = 512;
pub const MAX_PATH: usize = 63;

#[doc(hidden)]
pub mod wire {
    pub const READ: u8 = 1;
    pub const REPLACE: u8 = 2;
    pub const PATH: u8 = 3;
    pub const DATA: u8 = 4;
    pub const EXECUTE: u8 = 5;
    pub const GENERATION_LOW: u8 = 6;
    pub const GENERATION_HIGH: u8 = 7;
    pub const FETCH: u8 = 8;
    pub const WIDTH: usize = 7;
    pub const VALUE_MASK: u64 = (1 << 56) - 1;
}

/// A route to the package-selected file service. Supply an absolute monotonic
/// deadline for the complete operation, or `u64::MAX` to wait indefinitely.
/// After a lost replace reply, read the current generation before trying again.
pub struct Client {
    server: u64,
    deadline_ns: u64,
}

impl Client {
    pub const fn new(server: u64, deadline_ns: u64) -> Self {
        Self { server, deadline_ns }
    }

    fn call(&self, tag: u8, arg: u64) -> Result<u64, i64> {
        let reply = ipc::call(self.server, u64::from(tag) << 56 | arg, self.deadline_ns)?;
        if (reply as i64) < 0 { Err(reply as i64) } else { Ok(reply) }
    }

    fn send(&self, tag: u8, bytes: &[u8]) -> Result<(), i64> {
        for part in bytes.chunks(wire::WIDTH) {
            let mut word = [0u8; 8];
            word[..part.len()].copy_from_slice(part);
            self.call(tag, u64::from_le_bytes(word))?;
        }
        Ok(())
    }

    fn begin(&self, tag: u8, path: &[u8], len: usize) -> Result<(), i64> {
        if path.is_empty() { return Err(-2); }
        if path.len() > MAX_PATH { return Err(-36); }
        if len > MAX_FILE { return Err(-27); }
        self.call(tag, path.len() as u64 | ((len as u64) << 8))?;
        self.send(wire::PATH, path)
    }

    fn generation(&self) -> Result<u64, i64> {
        let lo = u32::try_from(self.call(wire::GENERATION_LOW, 0)?).map_err(|_| -5i64)?;
        let hi = u32::try_from(self.call(wire::GENERATION_HIGH, 0)?).map_err(|_| -5i64)?;
        Ok(u64::from(hi) << 32 | u64::from(lo))
    }

    /// Read the full, integrity-checked file. `out` is only modified on success.
    pub fn read(&mut self, path: &[u8], out: &mut [u8; MAX_FILE]) -> Result<(u64, usize), i64> {
        self.begin(wire::READ, path, 0)?;
        let len = self.call(wire::EXECUTE, 0)? as usize;
        if len > MAX_FILE { return Err(-5); }
        let generation = self.generation()?;
        let mut result = [0u8; MAX_FILE];
        for (n, chunk) in result[..len].chunks_mut(wire::WIDTH).enumerate() {
            let bytes = self.call(wire::FETCH, (n * wire::WIDTH) as u64)?.to_le_bytes();
            chunk.copy_from_slice(&bytes[..chunk.len()]);
        }
        *out = result;
        Ok((generation, len))
    }

    /// Replace the complete named file. Success returns its committed generation.
    pub fn replace(&mut self, path: &[u8], data: &[u8]) -> Result<u64, i64> {
        self.begin(wire::REPLACE, path, data.len())?;
        self.send(wire::DATA, data)?;
        self.call(wire::EXECUTE, 0)?;
        self.generation()
    }
}
