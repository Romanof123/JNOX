//! Read-only FAT32 on a clean, unpartitioned 512-byte-sector volume.
//! Names use ASCII 8.3 aliases. Long-name slots are never interpreted.
//! Cluster numbering, BPB fields and clean bits follow Microsoft FAT v1.03.
use crate::Disk;

const BAD: i64 = -74;
const UNSUPPORTED: i64 = -95;
const MAX_CHAIN: u32 = 4096;
const MASK: u32 = 0x0fff_ffff;
const LAST_DATA: u32 = 0x0fff_ffef;
const EOC: u32 = 0x0fff_fff8;

fn le16(bytes: &[u8], at: usize) -> u16 {
    u16::from_le_bytes([bytes[at], bytes[at + 1]])
}

#[cfg(test)]
#[path = "fat32_tests.rs"]
mod tests;

fn le32(bytes: &[u8], at: usize) -> u32 {
    u32::from_le_bytes([bytes[at], bytes[at + 1], bytes[at + 2], bytes[at + 3]])
}

pub struct Fat32 {
    fat_start: u64,
    fat_sectors: u64,
    copies_to_check: u8,
    data_start: u64,
    sectors_per_cluster: u32,
    last_cluster: u32,
    root: u32,
}

struct Entry {
    cluster: u32,
    size: u32,
    directory: bool,
}

fn short_name(component: &[u8]) -> Result<[u8; 11], i64> {
    let mut parts = component.split(|&c| c == b'.');
    let base = parts.next().unwrap_or_default();
    let extension = parts.next();
    if base.is_empty() || base.len() > 8 || parts.next().is_some()
        || extension.is_some_and(|ext| ext.is_empty() || ext.len() > 3)
    {
        return Err(UNSUPPORTED);
    }
    let mut key = [b' '; 11];
    for (word, start) in [(base, 0), (extension.unwrap_or_default(), 8)] {
        for (index, byte) in word.iter().copied().enumerate() {
            if !byte.is_ascii_graphic() || b"\"*+,:;<=>?[\\]|/".contains(&byte) {
                return Err(UNSUPPORTED);
            }
            key[start + index] = byte.to_ascii_uppercase();
        }
    }
    Ok(key)
}

impl Fat32 {
    pub fn mount<D: Disk>(disk: &mut D) -> Result<Self, i64> {
        let mut boot = [0; 512];
        disk.read(0, &mut boot)?;
        if boot[510..512] != [0x55, 0xaa] { return Err(BAD); }
        if le16(&boot, 11) != 512 || le16(&boot, 17) != 0 || le16(&boot, 19) != 0 || le16(&boot, 22) != 0
            || le16(&boot, 42) != 0
        {
            return Err(UNSUPPORTED);
        }
        let spc = u32::from(boot[13]);
        let reserved = u64::from(le16(&boot, 14));
        let copies = boot[16];
        let total = u64::from(le32(&boot, 32));
        let fat_sectors = u64::from(le32(&boot, 36));
        let flags = le16(&boot, 40);
        if !spc.is_power_of_two() || spc > 64 || !(1..=2).contains(&copies) {
            return Err(UNSUPPORTED);
        }
        if reserved == 0 || fat_sectors == 0 || total > disk.sectors() || flags & 0xff70 != 0
            || (boot[21] != 0xf0 && boot[21] < 0xf8) || boot[65] & 3 != 0
        {
            return Err(BAD);
        }
        let data_start = reserved + u64::from(copies) * fat_sectors;
        let clusters = total.checked_sub(data_start).ok_or(BAD)? / u64::from(spc);
        if clusters < 65_525 { return Err(UNSUPPORTED); }
        if clusters + 1 > u64::from(LAST_DATA) || clusters + 2 > fat_sectors * 128 {
            return Err(BAD);
        }
        let (active, copies_to_check) = if flags & 0x80 == 0 {
            (0, copies)
        } else {
            let active = (flags & 15) as u8;
            if active >= copies { return Err(BAD); }
            (active, 1)
        };
        let fs = Self {
            fat_start: reserved + u64::from(active) * fat_sectors,
            fat_sectors, copies_to_check, data_start, sectors_per_cluster: spc,
            last_cluster: (clusters + 1) as u32, root: le32(&boot, 44),
        };
        fs.first_sector(fs.root)?;
        // FAT[1] has both the clean-shutdown and the no-I/O-error bit set.
        if fs.fat_entry(disk, 0)? != (0x0fff_ff00 | u32::from(boot[21]))
            || fs.fat_entry(disk, 1)? != MASK
        {
            return Err(BAD);
        }
        fs.next(disk, fs.root)?;
        Ok(fs)
    }

    fn first_sector(&self, cluster: u32) -> Result<u64, i64> {
        if !(2..=self.last_cluster).contains(&cluster) { return Err(BAD); }
        Ok(self.data_start + u64::from(cluster - 2) * u64::from(self.sectors_per_cluster))
    }

    fn fat_entry<D: Disk>(&self, disk: &mut D, cluster: u32) -> Result<u32, i64> {
        let lba = self.fat_start + u64::from(cluster / 128);
        let offset = (cluster % 128) as usize * 4;
        let mut sector = [0; 512];
        disk.read(lba, &mut sector)?;
        let value = le32(&sector, offset) & MASK;
        if self.copies_to_check == 2 {
            disk.read(lba + self.fat_sectors, &mut sector)?;
            if le32(&sector, offset) & MASK != value { return Err(BAD); }
        }
        Ok(value)
    }

    fn next<D: Disk>(&self, disk: &mut D, cluster: u32) -> Result<Option<u32>, i64> {
        let value = self.fat_entry(disk, cluster)?;
        if value >= EOC { return Ok(None); }
        self.first_sector(value)?;
        Ok(Some(value))
    }

    fn find<D: Disk>(&self, disk: &mut D, directory: u32, key: &[u8; 11]) -> Result<Entry, i64> {
        let mut cluster = directory;
        let mut found = None;
        let mut end_of_names = false;
        let mut checkpoint = directory;
        let mut distance = 0;
        let mut interval = 1;
        for _ in 0..MAX_CHAIN {
            let lba = self.first_sector(cluster)?;
            if !end_of_names {
                let mut buf = [0; 512];
                for index in 0..self.sectors_per_cluster {
                    disk.read(lba + u64::from(index), &mut buf)?;
                    for row in buf.chunks_exact(32) {
                        if row[0] == 0 {
                            end_of_names = true;
                            break;
                        }
                        let attr = row[11];
                        if row[0] == 0xe5 || attr & 0x08 != 0 || &row[..11] != key { continue; }
                        if found.is_some() || attr & 0xc0 != 0 { return Err(BAD); }
                        let directory = attr & 0x10 != 0;
                        let size = le32(row, 28);
                        let start = (u32::from(le16(row, 20)) << 16) | u32::from(le16(row, 26));
                        if directory && size != 0 { return Err(BAD); }
                        if size != 0 || directory {
                            self.first_sector(start)?;
                        } else if start != 0 {
                            return Err(BAD);
                        }
                        found = Some(Entry { cluster: start, size, directory });
                    }
                    if end_of_names { break; }
                }
            }
            let Some(next) = self.next(disk, cluster)? else { return found.ok_or(-2); };
            // Brent's constant-space cycle check also covers allocated tails
            // following the logical end marker and directories containing a hit.
            if next == checkpoint { return Err(BAD); }
            distance += 1;
            if distance == interval {
                checkpoint = next;
                distance = 0;
                interval *= 2;
            }
            cluster = next;
        }
        Err(UNSUPPORTED)
    }

    /// Return file size and bytes copied. Even EOF validates the selected
    /// file's complete chain. The transfer buffer changes only on success.
    pub fn read_at<D: Disk>(&self, disk: &mut D, components: &[&[u8]], offset: u64,
                             out: &mut [u8]) -> Result<(u64, usize), i64> {
        if out.len() > 512 { return Err(-22); }
        let (name, parents) = components.split_last().ok_or(-21i64)?;
        let mut dir = self.root;
        for parent in parents {
            let entry = self.find(disk, dir, &short_name(parent)?)?;
            if !entry.directory { return Err(-20); }
            dir = entry.cluster;
        }
        let file = self.find(disk, dir, &short_name(name)?)?;
        if file.directory { return Err(-21); }
        let size = u64::from(file.size);
        let cluster_bytes = u64::from(self.sectors_per_cluster) * 512;
        let clusters = size.div_ceil(cluster_bytes);
        if clusters > u64::from(MAX_CHAIN) { return Err(UNSUPPORTED); }
        let count = size.saturating_sub(offset).min(out.len() as u64) as usize;
        let mut result = [0; 512];
        let mut buf = [0; 512];
        let mut cluster = file.cluster;
        for index in 0..clusters {
            let lba = self.first_sector(cluster)?;
            let base = index * cluster_bytes;
            let mut position = offset.max(base);
            let end = (offset + count as u64).min(base + cluster_bytes);
            while position < end {
                let within = position - base;
                disk.read(lba + within / 512, &mut buf)?;
                let start = (within % 512) as usize;
                let n = ((end - position) as usize).min(512 - start);
                let dest = (position - offset) as usize;
                result[dest..dest + n].copy_from_slice(&buf[start..start + n]);
                position += n as u64;
            }
            match (index + 1 == clusters, self.next(disk, cluster)?) {
                (false, Some(next)) => cluster = next,
                (true, None) => (),
                _ => return Err(BAD),
            }
        }
        out[..count].copy_from_slice(&result[..count]);
        Ok((size, count))
    }
}
