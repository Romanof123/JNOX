//! Bounded access to a single selected filesystem on a 512-byte-sector device.
#![no_std]
#![forbid(unsafe_code)]

mod ext4;
mod exfat;
mod fat32;

pub trait Disk {
    fn sectors(&self) -> u64;
    fn read(&mut self, lba: u64, out: &mut [u8; 512]) -> Result<(), i64>;
    fn flush_supported(&mut self) -> Result<bool, i64> { Ok(false) }
    fn write(&mut self, _lba: u64, _data: &[u8; 512]) -> Result<(), i64> { Err(-30) }
    fn flush(&mut self) -> Result<(), i64> { Err(-95) }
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

pub enum Format { Fat12, Fat16, Fat32, Exfat, Ext4 }

impl Format {
    pub fn from_name(name: &[u8]) -> Result<Self, i64> {
        match name {
            b"fat12" => Ok(Self::Fat12),
            b"fat16" => Ok(Self::Fat16),
            b"fat32" => Ok(Self::Fat32),
            b"exfat" => Ok(Self::Exfat),
            b"ext4" => Ok(Self::Ext4),
            _ => Err(-95),
        }
    }
}

enum Backend { Fat(fat32::Fat), Exfat(exfat::Exfat), Ext4(ext4::Ext4) }

#[derive(Clone, Copy, PartialEq, Eq)]
enum Access { ReadOnly, Writable, Uncertain }

pub struct Media<D> {
    device: D,
    backend: Backend,
    access: Access,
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
    pub fn mount(device: D, format: Format) -> Result<Self, i64> {
        Self::open(device, format, Access::ReadOnly)
    }

    /// Select this constructor only for an owner with the package's write
    /// grant. Each mutation also requires the device to support flush.
    pub fn mount_writable(device: D, format: Format) -> Result<Self, i64> {
        Self::open(device, format, Access::Writable)
    }

    fn open(mut device: D, format: Format, access: Access) -> Result<Self, i64> {
        let mut disk = BoundedDisk { device: &mut device, remaining: MAX_READS_PER_REQUEST };
        let backend = match format {
            Format::Fat12 => Backend::Fat(fat32::Fat::mount_as(&mut disk, fat32::FatKind::Fat12)?),
            Format::Fat16 => Backend::Fat(fat32::Fat::mount_as(&mut disk, fat32::FatKind::Fat16)?),
            Format::Fat32 => Backend::Fat(fat32::Fat::mount_as(&mut disk, fat32::FatKind::Fat32)?),
            Format::Exfat => Backend::Exfat(exfat::Exfat::mount(&mut disk)?),
            Format::Ext4 => Backend::Ext4(ext4::Ext4::mount(&mut disk)?),
        };
        Ok(Self { device, backend, access })
    }

    /// Read at most one sector of file data. The caller's buffer is updated
    /// only after validating the entire requested span.
    pub fn read_at(&mut self, path: &[u8], offset: u64, out: &mut [u8]) -> Result<(u64, usize), i64> {
        if self.access == Access::Uncertain { return Err(-5); }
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

    /// Overwrite allocated bytes in an existing regular file. No metadata is
    /// changed. Completion is returned only after the backing flush succeeds.
    /// A failed mutation invalidates this mount, including later reads.
    pub fn write_at(&mut self, path: &[u8], offset: u64, bytes: &[u8]) -> Result<usize, i64> {
        match self.access {
            Access::ReadOnly => return Err(-30),
            Access::Uncertain => return Err(-5),
            Access::Writable => {}
        }
        let mut names: [&[u8]; 4] = [&[]; 4];
        let n = components(path, &mut names)?;
        let backend = &self.backend;
        overwrite(&mut self.device, &mut self.access, offset, bytes, |disk, sector| {
            match backend {
                Backend::Fat(fs) => fs.writable_sector(disk, &names[..n], sector),
                Backend::Exfat(fs) => fs.writable_sector(disk, &names[..n], sector),
                Backend::Ext4(fs) => fs.writable_sector(disk, &names[..n], sector),
            }
        })
    }
}

fn overwrite<D: Disk>(
    device: &mut D, access: &mut Access, offset: u64, bytes: &[u8],
    mut resolve: impl FnMut(&mut BoundedDisk<'_, D>, u64) -> Result<(u64, u64), i64>,
) -> Result<usize, i64> {
    if bytes.is_empty() || bytes.len() > 512 { return Err(-22); }
    let end = offset.checked_add(bytes.len() as u64).ok_or(-27i64)?;
    if end > MAX_FILE_SIZE { return Err(-27); }
    if !device.flush_supported()? { return Err(-95); }

    // A request can straddle one sector boundary. Resolve and stage both
    // original sectors before submitting either write.
    let mut data = [[0; 512]; 2];
    let mut lbas = [0; 2];
    let mut length = None;
    let start = (offset % 512) as usize;
    let count = (start + bytes.len()).div_ceil(512);
    let mut used = 0;
    let mut disk = BoundedDisk { device, remaining: MAX_READS_PER_REQUEST };
    for i in 0..count {
        let (size, lba) = resolve(&mut disk, offset / 512 + i as u64)?;
        if length.is_some_and(|earlier| earlier != size) || lbas[..i].contains(&lba) {
            return Err(-74);
        }
        if size > MAX_FILE_SIZE || end > size { return Err(-27); }
        length = Some(size);
        disk.read(lba, &mut data[i])?;
        lbas[i] = lba;
        let first = if i == 0 { start } else { 0 };
        let take = (512 - first).min(bytes.len() - used);
        data[i][first..first + take].copy_from_slice(&bytes[used..used + take]);
        used += take;
    }

    *access = Access::Uncertain;
    for i in 0..count { device.write(lbas[i], &data[i])?; }
    device.flush()?;
    *access = Access::Writable;
    Ok(used)
}

#[cfg(test)]
mod write_tests;
