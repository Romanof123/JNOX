//! Bounded FAT12, FAT16 and FAT32 on a clean, unpartitioned 512-byte-sector volume.
//! Names use ASCII 8.3 aliases. Long-name slots are never interpreted.
//! Cluster numbering, BPB fields and clean bits follow Microsoft FAT v1.03.
use crate::Disk;

const BAD: i64 = -74;
const UNSUPPORTED: i64 = -95;
const MAX_CHAIN: u32 = 4096;

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum FatKind { Fat12, Fat16, Fat32 }

impl FatKind {
    fn mask(self) -> u32 {
        match self { Self::Fat12 => 0xfff, Self::Fat16 => 0xffff, Self::Fat32 => 0x0fff_ffff }
    }

    fn classify(clusters: u64) -> Self {
        match clusters { 0..4085 => Self::Fat12, 4085..65525 => Self::Fat16, _ => Self::Fat32 }
    }

    fn entry_offset(self, cluster: u64) -> u64 {
        match self {
            Self::Fat12 => cluster + cluster / 2,
            Self::Fat16 => cluster * 2,
            Self::Fat32 => cluster * 4,
        }
    }

    fn entry_width(self) -> u64 { if self == Self::Fat32 { 4 } else { 2 } }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Directory {
    Fixed { start: u64, entries: u16 },
    Chain(u32),
}

fn le16(bytes: &[u8], at: usize) -> u16 {
    u16::from_le_bytes([bytes[at], bytes[at + 1]])
}

#[cfg(test)]
#[path = "fat32_tests.rs"]
mod tests;

// Names used by the original FAT32-specific fixtures.
#[cfg(test)]
type Fat32 = Fat;
#[cfg(test)]
const MASK: u32 = 0x0fff_ffff;
#[cfg(test)]
const EOC: u32 = 0x0fff_fff8;

fn le32(bytes: &[u8], at: usize) -> u32 {
    u32::from_le_bytes([bytes[at], bytes[at + 1], bytes[at + 2], bytes[at + 3]])
}

pub(super) struct Fat {
    kind: FatKind,
    fat_start: u64,
    fat_sectors: u64,
    copies_to_check: u8,
    data_start: u64,
    sectors_per_cluster: u32,
    last_cluster: u32,
    root: Directory,
}

struct Entry {
    cluster: u32,
    size: u32,
    directory: bool,
    readonly: bool,
    location: (u64, usize),
}

fn parse_entry(row: &[u8], location: (u64, usize)) -> Result<Entry, i64> {
    let attr = row[11];
    let directory = attr & 0x10 != 0;
    let size = le32(row, 28);
    if attr & 0xc8 != 0 || (directory && size != 0) { return Err(BAD); }
    let cluster = (u32::from(le16(row, 20)) << 16) | u32::from(le16(row, 26));
    if size == 0 && !directory && cluster != 0 { return Err(BAD); }
    Ok(Entry { size, cluster, directory, readonly: attr & 1 != 0, location })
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

impl Fat {
    #[cfg(test)]
    fn mount<D: Disk>(disk: &mut D) -> Result<Self, i64> {
        Self::mount_as(disk, FatKind::Fat32)
    }

    pub(super) fn mount_as<D: Disk>(disk: &mut D, kind: FatKind) -> Result<Self, i64> {
        let mut boot = [0; 512];
        disk.read(0, &mut boot)?;
        if boot[510..512] != [0x55, 0xaa] { return Err(BAD); }
        if le16(&boot, 11) != 512 { return Err(UNSUPPORTED); }
        let spc = u32::from(boot[13]);
        let reserved = u64::from(le16(&boot, 14));
        let copies = boot[16];
        if !spc.is_power_of_two() || spc > 64 || !(1..=2).contains(&copies) {
            return Err(UNSUPPORTED);
        }
        let root_entries = le16(&boot, 17);
        let short_total = u64::from(le16(&boot, 19));
        let long_total = u64::from(le32(&boot, 32));
        if short_total != 0 && long_total != 0 { return Err(BAD); }
        let total = short_total.max(long_total);
        if reserved == 0 || total > disk.sectors() || (boot[21] != 0xf0 && boot[21] < 0xf8) {
            return Err(BAD);
        }
        // The old and new BPBs have different meanings at offset 36 onward.
        // Never interpret boot code or a classic volume ID as FAT32 fields.
        let short_fat = u64::from(le16(&boot, 22));
        let (fat_sectors, active, copies_to_check, root) = if kind == FatKind::Fat32 {
            if short_fat != 0 || root_entries != 0 || short_total != 0 || le16(&boot, 42) != 0 {
                return Err(UNSUPPORTED);
            }
            let flags = le16(&boot, 40);
            if flags & 0xff70 != 0 || boot[65] & 3 != 0 { return Err(BAD); }
            let (active, checked) = if flags & 0x80 == 0 { (0, copies) } else {
                let index = (flags & 15) as u8;
                if index >= copies { return Err(BAD); }
                (index, 1)
            };
            (u64::from(le32(&boot, 36)), active, checked, Directory::Chain(le32(&boot, 44)))
        } else {
            if short_fat == 0 || root_entries == 0 { return Err(UNSUPPORTED); }
            if matches!(boot[38], 0x28 | 0x29) && boot[37] & 3 != 0 { return Err(BAD); }
            let start = reserved + u64::from(copies) * short_fat;
            (short_fat, 0, copies, Directory::Fixed { start, entries: root_entries })
        };
        let data_start = reserved + u64::from(copies) * fat_sectors + u64::from(root_entries).div_ceil(16);
        let clusters = total.checked_sub(data_start).ok_or(BAD)? / u64::from(spc);
        if clusters == 0 || fat_sectors == 0 { return Err(BAD); }
        if FatKind::classify(clusters) != kind { return Err(UNSUPPORTED); }
        if kind.entry_offset(clusters + 1) + kind.entry_width() > fat_sectors * 512
            || (kind == FatKind::Fat32 && clusters + 1 > u64::from(kind.mask() - 16)) {
            return Err(BAD);
        }
        let fs = Self {
            kind,
            fat_start: reserved + u64::from(active) * fat_sectors,
            fat_sectors, copies_to_check, data_start, sectors_per_cluster: spc,
            last_cluster: (clusters + 1) as u32, root,
        };
        if fs.fat_entry(disk, 0)? != (kind.mask() & !0xff | u32::from(boot[21])) {
            return Err(BAD);
        }
        fs.check_clean(disk)?;
        if let Directory::Chain(cluster) = fs.root {
            fs.first_sector(cluster)?;
            fs.next(disk, cluster)?;
        }
        Ok(fs)
    }

    fn check_clean<D: Disk>(&self, disk: &mut D) -> Result<(), i64> {
        let reserved = self.fat_entry(disk, 1)?;
        let mask = self.kind.mask();
        // Entry 1 is an EOC marker. A cleared FAT16/FAT32 clean or
        // no-I/O-error bit cannot pass this check. Preserve FAT32's exact pin.
        if reserved < mask - 7 || (self.kind == FatKind::Fat32 && reserved != mask) {
            Err(BAD)
        } else { Ok(()) }
    }

    fn first_sector(&self, cluster: u32) -> Result<u64, i64> {
        if !(2..=self.last_cluster.min(self.kind.mask() - 16)).contains(&cluster) { return Err(BAD); }
        Ok(self.data_start + u64::from(cluster - 2) * u64::from(self.sectors_per_cluster))
    }

    fn read_entry<D: Disk>(&self, disk: &mut D, table: u64, cluster: u32) -> Result<u32, i64> {
        let position = self.kind.entry_offset(u64::from(cluster));
        if position + self.kind.entry_width() > self.fat_sectors * 512 { return Err(BAD); }
        let lba = table + position / 512;
        let offset = (position % 512) as usize;
        let mut sector = [0; 512];
        disk.read(lba, &mut sector)?;
        match self.kind {
            FatKind::Fat32 => Ok(le32(&sector, offset) & self.kind.mask()),
            FatKind::Fat16 => Ok(u32::from(le16(&sector, offset))),
            FatKind::Fat12 => {
                let lo = sector[offset];
                let hi = if offset == 511 {
                    disk.read(lba + 1, &mut sector)?;
                    sector[0]
                } else { sector[offset + 1] };
                let pair = u32::from(u16::from_le_bytes([lo, hi]));
                Ok(if cluster & 1 == 0 { pair & 0xfff } else { pair >> 4 })
            }
        }
    }

    fn fat_entry<D: Disk>(&self, disk: &mut D, cluster: u32) -> Result<u32, i64> {
        let value = self.read_entry(disk, self.fat_start, cluster)?;
        if self.copies_to_check == 2 &&
            self.read_entry(disk, self.fat_start + self.fat_sectors, cluster)? != value {
            return Err(BAD);
        }
        Ok(value)
    }

    fn next<D: Disk>(&self, disk: &mut D, cluster: u32) -> Result<Option<u32>, i64> {
        let value = self.fat_entry(disk, cluster)?;
        if value >= self.kind.mask() - 7 { return Ok(None); }
        self.first_sector(value)?;
        Ok(Some(value))
    }

    /// Return true when the end-of-directory marker is encountered. A classic
    /// root can end part way through the final sector without that marker.
    fn scan_rows<D: Disk>(disk: &mut D, start: u64, entries: u32,
        visit: &mut impl FnMut(&mut D, &[u8], (u64, usize)) -> Result<(), i64>) -> Result<bool, i64> {
        let mut buf = [0; 512];
        for index in 0..entries.div_ceil(16) {
            let lba = start + u64::from(index);
            disk.read(lba, &mut buf)?;
            let slots = (entries - index * 16).min(16) as usize;
            for (slot, row) in buf.chunks_exact(32).take(slots).enumerate() {
                if row[0] == 0 { return Ok(true); }
                if row[0] == 0xe5 || row[11] == 0x0f || row[11] & 0x18 == 0x08 { continue; }
                visit(disk, row, (lba, slot))?;
            }
        }
        Ok(false)
    }

    fn walk_directory<D: Disk>(&self, disk: &mut D, directory: Directory, forbidden: Option<u32>,
        mut visit: impl FnMut(&mut D, &[u8], (u64, usize)) -> Result<(), i64>) -> Result<(), i64> {
        let mut cluster = match directory {
            Directory::Fixed { start, entries } => {
                Self::scan_rows(disk, start, u32::from(entries), &mut visit)?;
                return Ok(());
            }
            Directory::Chain(cluster) => cluster,
        };
        let mut end_of_names = false;
        let mut checkpoint = cluster;
        let mut distance = 0;
        let mut interval = 1;
        for _ in 0..MAX_CHAIN {
            if Some(cluster) == forbidden { return Err(BAD); }
            let lba = self.first_sector(cluster)?;
            if !end_of_names {
                end_of_names = Self::scan_rows(disk, lba, self.sectors_per_cluster * 16, &mut visit)?;
            }
            let Some(next) = self.next(disk, cluster)? else { return Ok(()); };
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

    fn find<D: Disk>(&self, disk: &mut D, directory: Directory, key: &[u8; 11]) -> Result<Entry, i64> {
        let mut found = None;
        self.walk_directory(disk, directory, None, |_, row, location| {
            if &row[..11] == key {
                let entry = parse_entry(row, location)?;
                if entry.size != 0 || entry.directory { self.first_sector(entry.cluster)?; }
                if found.replace(entry).is_some() { return Err(BAD); }
            }
            Ok(())
        })?;
        found.ok_or(-2)
    }

    fn find_file<D: Disk>(&self, disk: &mut D, components: &[&[u8]]) -> Result<Entry, i64> {
        let (name, parents) = components.split_last().ok_or(-21i64)?;
        let mut dir = self.root;
        for parent in parents {
            let entry = self.find(disk, dir, &short_name(parent)?)?;
            if !entry.directory { return Err(-20); }
            dir = Directory::Chain(entry.cluster);
        }
        let file = self.find(disk, dir, &short_name(name)?)?;
        if file.directory { return Err(-21); }
        Ok(file)
    }

    fn walk_file<D: Disk>(&self, disk: &mut D, file: &Entry,
        mut visit: impl FnMut(&mut D, u64, u32) -> Result<(), i64>) -> Result<(), i64> {
        let cluster_bytes = u64::from(self.sectors_per_cluster) * 512;
        let clusters = u64::from(file.size).div_ceil(cluster_bytes);
        if clusters > u64::from(MAX_CHAIN) { return Err(UNSUPPORTED); }
        let mut cluster = file.cluster;
        for index in 0..clusters {
            self.first_sector(cluster)?;
            visit(disk, index, cluster)?;
            match (index + 1 == clusters, self.next(disk, cluster)?) {
                (false, Some(next)) => cluster = next,
                (true, None) => (),
                _ => return Err(BAD),
            }
        }
        Ok(())
    }

    /// Return file size and bytes copied. Even EOF validates the selected
    /// file's complete chain. The transfer buffer changes only on success.
    pub fn read_at<D: Disk>(&self, disk: &mut D, components: &[&[u8]], offset: u64,
                             out: &mut [u8]) -> Result<(u64, usize), i64> {
        if out.len() > 512 { return Err(-22); }
        let file = self.find_file(disk, components)?;
        let size = u64::from(file.size);
        let count = size.saturating_sub(offset).min(out.len() as u64) as usize;
        let mut result = [0; 512];
        let mut buf = [0; 512];
        let cluster_bytes = u64::from(self.sectors_per_cluster) * 512;
        self.walk_file(disk, &file, |disk, index, cluster| {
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
            Ok(())
        })?;
        out[..count].copy_from_slice(&result[..count]);
        Ok((size, count))
    }

    /// The FAT marks allocation, but does not identify the owner. Before an
    /// overwrite, establish that the target cluster belongs to no directory
    /// and is unreachable from every other live regular file.
    fn check_owner<D: Disk>(&self, disk: &mut D, owner: &Entry, target: u32) -> Result<(), i64> {
        let mut dirs = [self.root; 32];
        let mut next_dir = 0;
        let mut count = 1;
        while next_dir < count {
            let dir = dirs[next_dir];
            next_dir += 1;
            self.walk_directory(disk, dir, Some(target), |disk, row, location| {
                let entry = parse_entry(row, location)?;
                if entry.directory {
                    if &row[..11] == b".          " || &row[..11] == b"..         " {
                        return Ok(());
                    }
                    self.first_sector(entry.cluster)?;
                    let child = Directory::Chain(entry.cluster);
                    if dirs[..count].contains(&child) { return Err(BAD); }
                    *dirs.get_mut(count).ok_or(UNSUPPORTED)? = child;
                    count += 1;
                } else if entry.location != owner.location {
                    self.walk_file(disk, &entry, |_, _, cluster| {
                        if cluster == target { Err(BAD) } else { Ok(()) }
                    })?;
                }
                Ok(())
            })?;
        }
        Ok(())
    }

    pub fn writable_sector<D: Disk>(&self, disk: &mut D, components: &[&[u8]], file_sector: u64)
        -> Result<(u64, u64), i64> {
        self.check_clean(disk)?;
        let file = self.find_file(disk, components)?;
        if file.readonly { return Err(-13); }
        let size = u64::from(file.size);
        if file_sector >= size.div_ceil(512) { return Err(-34); }
        let spc = u64::from(self.sectors_per_cluster);
        let mut target = None;
        self.walk_file(disk, &file, |_, index, cluster| {
            if index == file_sector / spc { target = Some(cluster); }
            Ok(())
        })?;
        let target = target.ok_or(BAD)?;
        self.check_owner(disk, &file, target)?;
        Ok((size, self.first_sector(target)? + file_sector % spc))
    }
}
