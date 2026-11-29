//! Read-only access to a single selected filesystem on a 512-byte-sector device.
#![no_std]
#![forbid(unsafe_code)]

mod ext4;
mod exfat;
mod fat32;

pub trait Disk {
    fn sectors(&self) -> u64;
    fn read(&mut self, lba: u64, out: &mut [u8; 512]) -> Result<(), i64>;
}

pub const MAX_FILE_SIZE: u64 = 64 * 1024 * 1024;
pub const MAX_READS_PER_REQUEST: usize = 8192;

struct BoundedDisk<'a, D> {
    device: &'a mut D,
    remaining: usize,
}

impl<D: Disk> Disk for BoundedDisk<'_, D> {
    fn sectors(&self) -> u64 { self.device.sectors() }

    fn read(&mut self, lba: u64, out: &mut [u8; 512]) -> Result<(), i64> {
        if lba >= self.sectors() { return Err(-74); }
        self.remaining = self.remaining.checked_sub(1).ok_or(-7i64)?;
        self.device.read(lba, out)
    }
}

pub enum Format { Fat32, Exfat, Ext4 }

impl Format {
    pub fn from_name(name: &[u8]) -> Result<Self, i64> {
        match name {
            b"fat32" => Ok(Self::Fat32),
            b"exfat" => Ok(Self::Exfat),
            b"ext4" => Ok(Self::Ext4),
            _ => Err(-95),
        }
    }
}

enum Backend { Fat(fat32::Fat32), Exfat(exfat::Exfat), Ext4(ext4::Ext4) }

pub struct Media<D> {
    device: D,
    backend: Backend,
}

fn components<'a>(path: &'a [u8], names: &mut [&'a [u8]; 4]) -> Result<usize, i64> {
    if path.len() > 63 { return Err(-36); }
    let rest = path.strip_prefix(b"/media/").ok_or(-22i64)?;
    let mut count = 0;
    for name in rest.split(|&b| b == b'/') {
        if name.is_empty() || name == b"." || name == b".." ||
            !name.iter().all(|&b| (0x20..=0x7e).contains(&b) && b != b'\\') {
            return Err(-22);
        }
        *names.get_mut(count).ok_or(-36i64)? = name;
        count += 1;
    }
    Ok(count)
}

impl<D: Disk> Media<D> {
    pub fn mount(mut device: D, format: Format) -> Result<Self, i64> {
        let mut disk = BoundedDisk { device: &mut device, remaining: MAX_READS_PER_REQUEST };
        let backend = match format {
            Format::Fat32 => Backend::Fat(fat32::Fat32::mount(&mut disk)?),
            Format::Exfat => Backend::Exfat(exfat::Exfat::mount(&mut disk)?),
            Format::Ext4 => Backend::Ext4(ext4::Ext4::mount(&mut disk)?),
        };
        Ok(Self { device, backend })
    }

    /// Read at most one sector of file data. The caller's buffer is updated
    /// only after validating the entire requested span.
    pub fn read_at(&mut self, path: &[u8], offset: u64, out: &mut [u8]) -> Result<(u64, usize), i64> {
        if out.is_empty() || out.len() > 512 { return Err(-22); }
        let mut names: [&[u8]; 4] = [&[]; 4];
        let n = components(path, &mut names)?;
        let mut staging = [0u8; 512];
        let chunk = &mut staging[..out.len()];
        let mut disk = BoundedDisk { device: &mut self.device, remaining: MAX_READS_PER_REQUEST };
        let (size, copied) = match &self.backend {
            Backend::Fat(fs) => fs.read_at(&mut disk, &names[..n], offset, chunk)?,
            Backend::Exfat(fs) => fs.read_at(&mut disk, &names[..n], offset, chunk)?,
            Backend::Ext4(fs) => fs.read_at(&mut disk, &names[..n], offset, chunk)?,
        };
        if size > MAX_FILE_SIZE { return Err(-27); }
        if copied as u64 != size.saturating_sub(offset).min(out.len() as u64) { return Err(-74); }
        out[..copied].copy_from_slice(&staging[..copied]);
        Ok((size, copied))
    }
}
