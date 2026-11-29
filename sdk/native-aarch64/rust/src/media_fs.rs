//! Bounded native file reads and optional in-place media writes.
use crate::ipc;

#[doc(hidden)]
pub mod wire {
    pub const READ: u8 = 1;
    pub const PATH: u8 = 2;
    pub const OFFSET_HIGH: u8 = 3;
    pub const EXECUTE: u8 = 4;
    pub const FETCH: u8 = 5;
    pub const WRITE: u8 = 6;
    pub const DATA: u8 = 7;
    pub const WIDTH: usize = 7;
    pub const VALUE_MASK: u64 = (1 << 56) - 1;
}

/// One single-threaded client session on the configured IPC route. A deadline
/// is absolute monotonic nanoseconds for the entire operation.
pub struct Client {
    service: u64,
    deadline_ns: u64,
}

impl Client {
    pub const fn new(service: u64, deadline_ns: u64) -> Self { Self { service, deadline_ns } }

    fn call(&self, opcode: u8, value: u64) -> Result<u64, i64> {
        let reply = ipc::call(self.service, u64::from(opcode) << 56 | value, self.deadline_ns)?;
        if (reply as i64) < 0 { Err(reply as i64) } else { Ok(reply) }
    }

    fn send(&self, opcode: u8, input: &[u8]) -> Result<(), i64> {
        for chunk in input.chunks(wire::WIDTH) {
            let mut bytes = [0u8; 8];
            bytes[..chunk.len()].copy_from_slice(chunk);
            self.call(opcode, u64::from_le_bytes(bytes))?;
        }
        Ok(())
    }

    fn begin(&self, opcode: u8, path: &[u8], offset: u64, amount: usize) -> Result<(), i64> {
        if path.is_empty() || amount == 0 || amount > 512 { return Err(-22); }
        if path.len() > 63 { return Err(-36); }
        self.call(opcode, path.len() as u64 | ((amount as u64) << 8))?;
        self.send(wire::PATH, path)?;
        self.call(wire::OFFSET_HIGH, offset >> 32)?;
        Ok(())
    }

    /// Return (file length, bytes copied). Zero bytes denotes end-of-file.
    /// The destination remains intact if lookup, device I/O or IPC fails.
    pub fn read_at(&mut self, path: &[u8], offset: u64, out: &mut [u8]) -> Result<(u64, usize), i64> {
        self.begin(wire::READ, path, offset, out.len())?;
        let result = self.call(wire::EXECUTE, offset & u64::from(u32::MAX))?;
        let len = (result & 1023) as usize;
        let size = result >> 10;
        if len as u64 != size.saturating_sub(offset).min(out.len() as u64) { return Err(-5); }
        let mut staged = [0u8; 512];
        for (idx, dst) in staged[..len].chunks_mut(wire::WIDTH).enumerate() {
            let word = self.call(wire::FETCH, (idx * wire::WIDTH) as u64)?;
            dst.copy_from_slice(&word.to_le_bytes()[..dst.len()]);
        }
        out[..len].copy_from_slice(&staged[..len]);
        Ok((size, len))
    }

    /// Overwrite existing allocated file bytes and flush before successful
    /// return. A read-only service rejects the request before payload transfer.
    pub fn write_at(&mut self, path: &[u8], offset: u64, data: &[u8]) -> Result<usize, i64> {
        self.begin(wire::WRITE, path, offset, data.len())?;
        self.send(wire::DATA, data)?;
        let n = self.call(wire::EXECUTE, offset & u64::from(u32::MAX))?;
        if n == data.len() as u64 { Ok(data.len()) } else { Err(-5) }
    }
}
