//! Bounded storage for the CAP-007 reference volume. The caller serializes one
//! exclusive block owner and authorizes IPC callers before invoking this API.
#![no_std]
#![forbid(unsafe_code)]

pub const SECTOR_BYTES: usize = 512;
pub const FILE_PATH: &[u8] = b"/safe/config";
type Sector = [u8; SECTOR_BYTES];

const MAGIC: &[u8; 8] = b"JNXSAFE1";
const EIO: i64 = -5;
const ENOENT: i64 = -2;
const EFBIG: i64 = -27;
const ENOSPC: i64 = -28;
const EBADMSG: i64 = -74;
const EOVERFLOW: i64 = -75;
const EOPNOTSUPP: i64 = -95;

/// Each operation returns only after the requested I/O has completed. An
/// error retains the native negative errno. A submitted write can have reached
/// storage even if its completion or a subsequent flush reports failure.
pub trait Block {
    fn capacity(&mut self) -> Result<u64, i64>;
    fn read(&mut self, lba: u64, out: &mut [u8; SECTOR_BYTES]) -> Result<(), i64>;
    fn write(&mut self, lba: u64, data: &[u8; SECTOR_BYTES]) -> Result<(), i64>;
    fn flush_supported(&mut self) -> Result<bool, i64>;
    fn flush(&mut self) -> Result<(), i64>;
}

fn crc32c(bytes: &[u8]) -> u32 {
    let mut crc = u32::MAX;
    for &byte in bytes {
        crc ^= u32::from(byte);
        for _ in 0..8 {
            crc = (crc >> 1) ^ (0x82f63b78 & 0u32.wrapping_sub(crc & 1));
        }
    }
    !crc
}

struct Record {
    generation: u64,
    length: usize,
    data_crc: u32,
}

impl Record {
    fn bank(&self) -> u8 {
        ((self.generation - 1) % 2) as u8
    }

    fn decode(sector: &Sector) -> Result<Self, i64> {
        let generation = u64::from_le_bytes(sector[8..16].try_into().unwrap());
        let length = u32::from_le_bytes(sector[16..20].try_into().unwrap()) as usize;
        let data_crc = u32::from_le_bytes(sector[24..28].try_into().unwrap());
        let header_crc = u32::from_le_bytes(sector[508..512].try_into().unwrap());
        let record = Self { generation, length, data_crc };
        if &sector[..8] != MAGIC || generation == 0 || length > SECTOR_BYTES
            || sector[20] != record.bank() || sector[21..24].iter().any(|&b| b != 0)
            || sector[28..508].iter().any(|&b| b != 0) || crc32c(&sector[..508]) != header_crc
        {
            return Err(EBADMSG);
        }
        Ok(record)
    }

    fn encode(&self, sector: &mut Sector) {
        sector.fill(0);
        sector[..8].copy_from_slice(MAGIC);
        sector[8..16].copy_from_slice(&self.generation.to_le_bytes());
        sector[16..20].copy_from_slice(&(self.length as u32).to_le_bytes());
        sector[20] = self.bank();
        sector[24..28].copy_from_slice(&self.data_crc.to_le_bytes());
        let crc = crc32c(&sector[..508]);
        sector[508..].copy_from_slice(&crc.to_le_bytes());
    }
}

pub struct Volume<B> {
    block: B,
    uncertain: bool,
}

impl<B: Block> Volume<B> {
    /// Validate an explicitly provisioned medium. No block writes occur here.
    pub fn mount(mut block: B) -> Result<Self, i64> {
        if block.capacity()? < 3 {
            return Err(ENOSPC);
        }
        let mut volume = Self { block, uncertain: false };
        volume.load(&mut [0; SECTOR_BYTES])?;
        Ok(volume)
    }

    fn load(&mut self, scratch: &mut Sector) -> Result<Record, i64> {
        if self.uncertain {
            return Err(EIO);
        }
        self.block.read(0, scratch)?;
        let record = Record::decode(scratch)?;
        self.block.read(1 + u64::from(record.bank()), scratch)?;
        if crc32c(scratch) != record.data_crc || scratch[record.length..].iter().any(|&b| b != 0) {
            return Err(EBADMSG);
        }
        Ok(record)
    }

    /// Copy a fully validated, zero-padded sector and return its generation
    /// and logical file length. On error the caller's buffer stays untouched.
    pub fn read(&mut self, path: &[u8], out: &mut [u8; SECTOR_BYTES]) -> Result<(u64, usize), i64> {
        if path != FILE_PATH {
            return Err(ENOENT);
        }
        let mut scratch = [0; SECTOR_BYTES];
        let record = self.load(&mut scratch)?;
        out.copy_from_slice(&scratch);
        Ok((record.generation, record.length))
    }

    /// Replace the whole named file. The returned generation is acknowledged
    /// only after both flushes. Any uncertain mutation closes this handle.
    pub fn replace(&mut self, path: &[u8], data: &[u8]) -> Result<u64, i64> {
        if path != FILE_PATH {
            return Err(ENOENT);
        }
        if data.len() > SECTOR_BYTES {
            return Err(EFBIG);
        }
        let mut scratch = [0; SECTOR_BYTES];
        let current = self.load(&mut scratch)?;
        let generation = current.generation.checked_add(1).ok_or(EOVERFLOW)?;
        if !self.block.flush_supported()? {
            return Err(EOPNOTSUPP);
        }
        scratch.fill(0);
        scratch[..data.len()].copy_from_slice(data);
        let next = Record { generation, length: data.len(), data_crc: crc32c(&scratch) };

        self.uncertain = true;
        self.block.write(1 + u64::from(next.bank()), &scratch)?;
        self.block.flush()?;
        next.encode(&mut scratch);
        self.block.write(0, &scratch)?;
        self.block.flush()?;
        self.uncertain = false;
        Ok(generation)
    }
}

#[cfg(test)]
mod tests;
