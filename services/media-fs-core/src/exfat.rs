//! Read-only exFAT 1.0. 512-byte sectors, one FAT, ASCII path components.
//! The root contains a single bitmap and up-case table. This profile requires
//! their FAT chains to be physically consecutive, as produced by mkfs.exfat.
use crate::Disk;

const BAD: i64 = -74;
const UNSUPPORTED: i64 = -95;
const END: u32 = 0xffff_ffff;
const MAX_CHAIN: u64 = 4096;
const MAX_DIRECTORY_BYTES: u64 = 1024 * 1024;
type Sector = [u8; 512];
type Entry = [u8; 32];

fn u16le(bytes: &[u8], at: usize) -> u16 {
    u16::from_le_bytes([bytes[at], bytes[at + 1]])
}
fn u32le(bytes: &[u8], at: usize) -> u32 {
    u32::from_le_bytes(bytes[at..at + 4].try_into().unwrap())
}
fn u64le(bytes: &[u8], at: usize) -> u64 {
    u64::from_le_bytes(bytes[at..at + 8].try_into().unwrap())
}
fn checksum32(value: u32, byte: u8) -> u32 {
    value.rotate_right(1).wrapping_add(u32::from(byte))
}
fn checksum16(value: u16, byte: u8) -> u16 {
    value.rotate_right(1).wrapping_add(u16::from(byte))
}

#[derive(Clone, Copy)]
struct Stream {
    first: u32,
    size: u64,
    valid: u64,
    consecutive: bool,
    directory: bool,
    read_only: bool,
}
impl Stream {
    fn system(entry: &Entry) -> Self {
        let size = u64le(entry, 24);
        Self { first: u32le(entry, 20), size, valid: size, consecutive: false, directory: false, read_only: true }
    }
}

pub struct Exfat {
    fat: u64,
    heap: u64,
    clusters: u32,
    sectors_per_cluster: u64,
    root: Stream,
    bitmap: Stream,
    upcase: Stream,
}

impl Exfat {
    pub fn mount<D: Disk>(disk: &mut D) -> Result<Self, i64> {
        let mut sector = [0; 512];
        disk.read(0, &mut sector)?;
        if &sector[3..11] != b"EXFAT   " { return Err(UNSUPPORTED); }
        if sector[11..64].iter().any(|b| *b != 0) || u16le(&sector, 510) != 0xaa55 {
            return Err(BAD);
        }
        let flags = u16le(&sector, 106);
        if sector[108] != 9 || sector[109] > 7 || sector[110] != 1 ||
            u16le(&sector, 104) != 0x0100 || flags != 0 { return Err(UNSUPPORTED); }
        let fat = u64::from(u32le(&sector, 80));
        let fat_size = u64::from(u32le(&sector, 84));
        let heap = u64::from(u32le(&sector, 88));
        let clusters = u32le(&sector, 92);
        let sectors_per_cluster = 1u64 << sector[109];
        let sectors = u64le(&sector, 72);
        if sectors > disk.sectors() || fat < 24 || fat + fat_size > heap ||
            clusters == 0 || clusters > 0xffff_fff5 ||
            fat_size * 128 < u64::from(clusters) + 2 ||
            heap + u64::from(clusters) * sectors_per_cluster > sectors { return Err(BAD); }
        let mut root = Stream { first: u32le(&sector, 96), size: 0, valid: 0, consecutive: false,
            directory: true, read_only: false };
        Self::check_boot(disk, &mut sector)?;
        let mut fs = Self { fat, heap, clusters, sectors_per_cluster, root, bitmap: root, upcase: root };
        let mut cluster = root.first;
        loop {
            fs.cluster_lba(cluster)?;
            root.size += fs.cluster_bytes();
            if root.size > MAX_DIRECTORY_BYTES { return Err(UNSUPPORTED); }
            match fs.next_cluster(disk, cluster)? {
                END => break,
                next => cluster = next,
            }
        }
        root.valid = root.size;
        fs.root = root;
        let mut entries = Entries::new(root);
        let (mut bitmap, mut upcase) = (None, None);
        let mut upcase_sum = 0;
        while let Some(entry) = entries.next(&fs, disk)? {
            match entry[0] {
                0 => break,
                0x81 => {
                    if bitmap.is_some() || entry[1] != 0 { return Err(BAD); }
                    bitmap = Some(Stream::system(&entry));
                }
                0x82 => {
                    if upcase.is_some() { return Err(BAD); }
                    upcase = Some(Stream::system(&entry));
                    upcase_sum = u32le(&entry, 4);
                }
                // File entry sets are validated when scanning for a pathname.
                0x85 => entries.skip(&fs, disk, entry[1])?,
                0x83 => (),
                tag if tag & 0x80 == 0 || tag & 0x20 != 0 => (),
                _ => return Err(UNSUPPORTED),
            }
        }
        fs.bitmap = bitmap.ok_or(BAD)?;
        fs.upcase = upcase.ok_or(BAD)?;
        if fs.bitmap.size != u64::from(clusters).div_ceil(8) ||
            fs.upcase.size < 4 || fs.upcase.size > 131072 || fs.upcase.size % 2 != 0 { return Err(BAD); }
        // System streams are FAT-described. Only after proving them physically
        // consecutive may bitmap and up-case lookups use a linear sector offset.
        fs.check_chain(disk, fs.bitmap, true, &[])?;
        fs.check_chain(disk, fs.upcase, true, &[])?;
        if fs.in_system(fs.bitmap.first, fs.upcase) || fs.in_system(fs.upcase.first, fs.bitmap) {
            return Err(BAD);
        }
        fs.check_chain(disk, fs.root, false, &[])?;
        for stream in [fs.bitmap, fs.upcase] {
            let count = stream.size.div_ceil(fs.cluster_bytes());
            for offset in 0..count {
                fs.allocated(disk, stream.first + offset as u32)?;
            }
        }
        fs.check_upcase(disk, upcase_sum)?;
        Ok(fs)
    }

    fn check_boot<D: Disk>(disk: &mut D, sector: &mut Sector) -> Result<(), i64> {
        let mut sum = 0;
        for lba in 0..11 {
            if lba != 0 { disk.read(lba, sector)?; }
            if (1..=8).contains(&lba) && u32le(sector, 508) != 0xaa55_0000 { return Err(BAD); }
            for (index, byte) in sector.iter().enumerate() {
                if lba != 0 || !matches!(index, 106 | 107 | 112) {
                    sum = checksum32(sum, *byte);
                }
            }
        }
        disk.read(11, sector)?;
        if sector.chunks_exact(4).any(|word| word != sum.to_le_bytes()) { return Err(BAD); }
        Ok(())
    }

    fn cluster_bytes(&self) -> u64 { self.sectors_per_cluster * 512 }

    fn cluster_lba(&self, cluster: u32) -> Result<u64, i64> {
        if cluster < 2 || cluster - 2 >= self.clusters { return Err(BAD); }
        Ok(self.heap + u64::from(cluster - 2) * self.sectors_per_cluster)
    }

    fn next_cluster<D: Disk>(&self, disk: &mut D, cluster: u32) -> Result<u32, i64> {
        self.cluster_lba(cluster)?;
        let mut buf = [0; 512];
        disk.read(self.fat + u64::from(cluster / 128), &mut buf)?;
        let next = u32le(&buf, (cluster % 128) as usize * 4);
        if next != END { self.cluster_lba(next)?; }
        Ok(next)
    }

    fn allocated<D: Disk>(&self, disk: &mut D, cluster: u32) -> Result<(), i64> {
        self.cluster_lba(cluster)?;
        let bit = u64::from(cluster - 2);
        let mut sector = [0; 512];
        disk.read(self.cluster_lba(self.bitmap.first)? + bit / 4096, &mut sector)?;
        if sector[(bit / 8 % 512) as usize] & (1 << (bit % 8)) == 0 { return Err(BAD); }
        Ok(())
    }

    fn in_system(&self, cluster: u32, system: Stream) -> bool {
        cluster >= system.first &&
            u64::from(cluster - system.first) < system.size.div_ceil(self.cluster_bytes())
    }

    fn contains<D: Disk>(&self, disk: &mut D, parent: Stream, cluster: u32) -> Result<bool, i64> {
        if parent.consecutive { return Ok(self.in_system(cluster, parent)); }
        let mut current = parent.first;
        let count = parent.size.div_ceil(self.cluster_bytes());
        for i in 0..count {
            if current == cluster { return Ok(true); }
            if i + 1 < count { current = self.next_cluster(disk, current)?; }
        }
        Ok(false)
    }

    fn check_chain<D: Disk>(&self, disk: &mut D, stream: Stream, system: bool,
                            parents: &[Stream]) -> Result<(), i64> {
        let count = stream.size.div_ceil(self.cluster_bytes());
        if count == 0 { return if stream.first == 0 { Ok(()) } else { Err(BAD) }; }
        if count > MAX_CHAIN { return Err(UNSUPPORTED); }
        let mut cluster = stream.first;
        for i in 0..count {
            self.cluster_lba(cluster)?;
            if !system {
                self.allocated(disk, cluster)?;
                if self.in_system(cluster, self.bitmap) || self.in_system(cluster, self.upcase) {
                    return Err(BAD);
                }
                for &parent in parents {
                    if self.contains(disk, parent, cluster)? { return Err(BAD); }
                }
            }
            if stream.consecutive {
                cluster += 1;
            } else {
                let next = self.next_cluster(disk, cluster)?;
                if (i + 1 == count) != (next == END) { return Err(BAD); }
                if system && next != END && next != cluster + 1 { return Err(UNSUPPORTED); }
                cluster = next;
            }
        }
        Ok(())
    }

    fn check_upcase<D: Disk>(&self, disk: &mut D, expected: u32) -> Result<(), i64> {
        let mut sum = 0;
        let mut codepoint = 0u32;
        let mut skip_length = false;
        let mut sector = [0; 512];
        let start = self.cluster_lba(self.upcase.first)?;
        for i in 0..self.upcase.size.div_ceil(512) {
            disk.read(start + i, &mut sector)?;
            let n = (self.upcase.size - i * 512).min(512) as usize;
            for pair in sector[..n].chunks_exact(2) {
                sum = checksum32(checksum32(sum, pair[0]), pair[1]);
                let mapping = u16le(pair, 0);
                if skip_length {
                    let end = codepoint + u32::from(mapping);
                    if mapping == 0 || (codepoint < 123 && end > 97) { return Err(BAD); }
                    codepoint = end;
                    skip_length = false;
                } else if mapping == 0xffff && codepoint != 0xffff {
                    skip_length = true;
                } else {
                    if codepoint < 128 && mapping != u16::from((codepoint as u8).to_ascii_uppercase()) {
                        return Err(BAD);
                    }
                    codepoint += 1;
                }
                if codepoint > 65536 { return Err(BAD); }
            }
        }
        if skip_length || codepoint != 65536 || expected != sum { return Err(BAD); }
        Ok(())
    }

    fn lookup<D: Disk>(&self, disk: &mut D, directory: Stream, name: &[u8]) -> Result<Stream, i64> {
        let mut entries = Entries::new(directory);
        let mut found = None;
        while let Some(entry) = entries.next(self, disk)? {
            match entry[0] {
                0 => break,
                0x85 => {
                    if let Some(stream) = self.file_entry(disk, &mut entries, entry, Some(name))? {
                        if found.is_some() { return Err(BAD); }
                        found = Some(stream);
                    }
                }
                0x81..=0x83 if directory.first == self.root.first => (),
                tag if tag & 0x80 == 0 || tag & 0x20 != 0 => (),
                _ => return Err(UNSUPPORTED),
            }
        }
        found.ok_or(-2)
    }

    fn file_entry<D: Disk>(&self, disk: &mut D, entries: &mut Entries, primary: Entry,
                           name: Option<&[u8]>) -> Result<Option<Stream>, i64> {
        let mut sum = 0;
        for (i, byte) in primary.iter().enumerate() {
            if i != 2 && i != 3 { sum = checksum16(sum, *byte); }
        }
        if primary[1] < 2 { return Err(BAD); }
        let extension = entries.next(self, disk)?.ok_or(BAD)?;
        if extension[0] != 0xc0 || !matches!(extension[1], 1 | 3) { return Err(BAD); }
        let length = usize::from(extension[3]);
        let name_entries = length.div_ceil(15);
        if length == 0 || name_entries + 1 > usize::from(primary[1]) { return Err(BAD); }
        if name_entries + 1 != usize::from(primary[1]) { return Err(UNSUPPORTED); }
        // A lookup compares names, while a write preflight inventories every live stream.
        let mut matched = name.is_none_or(|wanted| length == wanted.len());
        let mut hash = 0;
        let mut ascii = true;
        for byte in extension { sum = checksum16(sum, byte); }
        for n in 0..name_entries {
            let entry = entries.next(self, disk)?.ok_or(BAD)?;
            if entry[0] != 0xc1 { return Err(BAD); }
            for byte in entry { sum = checksum16(sum, byte); }
            for j in 0..15 {
                let index = n * 15 + j;
                let ch = u16le(&entry, j * 2 + 2);
                if index >= length {
                    if ch != 0 { return Err(BAD); }
                } else if ch >= 128 {
                    ascii = false;
                    matched = false;
                } else {
                    let c = ch as u8;
                    if !valid_char(c) { return Err(BAD); }
                    let upper = c.to_ascii_uppercase();
                    hash = checksum16(checksum16(hash, upper), 0);
                    if let Some(wanted) = name {
                        matched &= wanted.get(index).is_some_and(|byte| byte.to_ascii_uppercase() == upper);
                    }
                }
            }
        }
        if sum != u16le(&primary, 2) { return Err(BAD); }
        if !ascii { return Err(UNSUPPORTED); }
        if hash != u16le(&extension, 4) { return Err(BAD); }
        if !matched { return Ok(None); }
        let attributes = u16le(&primary, 4);
        let directory = attributes & 0x10 != 0;
        let size = u64le(&extension, 24);
        let valid = u64le(&extension, 8);
        if valid > size || directory && (size == 0 || valid != size || size % self.cluster_bytes() != 0) {
            return Err(BAD);
        }
        if directory && size > MAX_DIRECTORY_BYTES { return Err(UNSUPPORTED); }
        Ok(Some(Stream {first: u32le(&extension, 20), size, valid,
            consecutive: extension[1] == 3, directory, read_only: attributes & 1 != 0 }))
    }

    fn file<D: Disk>(&self, disk: &mut D, components: &[&[u8]]) -> Result<Stream, i64> {
        if components.is_empty() { return Err(-21); }
        if components.len() > 4 { return Err(-36); }
        let mut stream = self.root;
        let mut parents = [self.root; 4];
        for (depth, component) in components.iter().enumerate() {
            if !stream.directory { return Err(-20); }
            if component.is_empty() || component.len() > 255 || *component == b"." ||
                *component == b".." || !component.iter().copied().all(valid_char) { return Err(-22); }
            parents[depth] = stream;
            stream = self.lookup(disk, stream, component)?;
            self.check_chain(disk, stream, false, &parents[..=depth])?;
        }
        if stream.directory { return Err(-21); }
        Ok(stream)
    }

    pub fn read_at<D: Disk>(&self, disk: &mut D, components: &[&[u8]], offset: u64,
                            out: &mut [u8]) -> Result<(u64, usize), i64> {
        let stream = self.file(disk, components)?;
        let n = stream.size.saturating_sub(offset).min(out.len() as u64) as usize;
        let initialized = stream.valid.saturating_sub(offset).min(n as u64) as usize;
        if initialized != 0 { self.copy_data(disk, stream, offset, &mut out[..initialized])?; }
        out[initialized..n].fill(0);
        Ok((stream.size, n))
    }

    fn copy_data<D: Disk>(&self, disk: &mut D, stream: Stream, offset: u64, out: &mut [u8]) -> Result<(), i64> {
        let bytes = self.cluster_bytes();
        let mut cluster = self.cluster_at(disk, stream, offset / bytes)?;
        let mut within = offset % bytes;
        let mut delivered = 0;
        let mut sector = [0; 512];
        while delivered < out.len() {
            disk.read(self.cluster_lba(cluster)? + within / 512, &mut sector)?;
            let start = (within % 512) as usize;
            let count = (512 - start).min(out.len() - delivered);
            out[delivered..delivered + count].copy_from_slice(&sector[start..start + count]);
            within += count as u64;
            delivered += count;
            if within == bytes && delivered < out.len() {
                cluster = if stream.consecutive { cluster + 1 } else { self.next_cluster(disk, cluster)? };
                within = 0;
            }
        }
        Ok(())
    }

    // The caller has already validated the complete chain and its allocation bits.
    fn cluster_at<D: Disk>(&self, disk: &mut D, stream: Stream, index: u64) -> Result<u32, i64> {
        if index >= stream.size.div_ceil(self.cluster_bytes()) { return Err(BAD); }
        if stream.consecutive { return Ok(stream.first + index as u32); }
        let mut cluster = stream.first;
        for _ in 0..index { cluster = self.next_cluster(disk, cluster)?; }
        Ok(cluster)
    }

    /// Read-only preflight for overwrite of allocated, initialized file data.
    /// The mutating broker enforces the byte range and preserves the unused tail
    /// of a partial final sector. No allocation or directory writes take place.
    pub fn writable_sector<D: Disk>(&self, disk: &mut D, components: &[&[u8]], file_sector: u64)
                                    -> Result<(u64, u64), i64> {
        let file = self.file(disk, components)?;
        if file.read_only { return Err(-13); }
        if file.valid != file.size { return Err(UNSUPPORTED); }
        if file_sector >= file.size.div_ceil(512) { return Err(-34); }
        let cluster = self.cluster_at(disk, file, file_sector / self.sectors_per_cluster)?;
        self.check_exclusive(disk, cluster)?;
        Ok((file.size, self.cluster_lba(cluster)? + file_sector % self.sectors_per_cluster))
    }

    /// FAT chains/bitmap bits do not certify exclusive ownership. Reject a
    /// target claimed by any directory, by system metadata, or by multiple
    /// regular-file streams. Unknown active entries can own storage, so they
    /// cannot be skipped here. An inventory over budget fails before mutation.
    fn check_exclusive<D: Disk>(&self, disk: &mut D, target: u32) -> Result<(), i64> {
        if self.in_system(target, self.bitmap) || self.in_system(target, self.upcase) { return Err(BAD); }
        let mut dirs = [self.root; 32];
        let mut dirs_used = 1;
        let mut cursor = 0;
        let mut items = 0;
        let mut owned = false;
        while cursor < dirs_used {
            let directory = dirs[cursor];
            cursor += 1;
            if self.contains(disk, directory, target)? { return Err(BAD); }
            let mut entries = Entries::new(directory);
            while let Some(entry) = entries.next(self, disk)? {
                match entry[0] {
                    0 => break,
                    tag if tag & 0x80 == 0 => (),
                    0x81..=0x83 if directory.first == self.root.first => (),
                    0x85 => {
                        items += 1;
                        if items > 256 { return Err(UNSUPPORTED); }
                        let child = self.file_entry(disk, &mut entries, entry, None)?.ok_or(BAD)?;
                        self.check_chain(disk, child, false, &[])?;
                        if child.directory {
                            if dirs[..dirs_used].iter().any(|d| d.first == child.first) { return Err(BAD); }
                            if dirs_used == dirs.len() { return Err(UNSUPPORTED); }
                            dirs[dirs_used] = child;
                            dirs_used += 1;
                        } else if self.contains(disk, child, target)? {
                            if owned { return Err(BAD); }
                            owned = true;
                        }
                    }
                    _ => return Err(UNSUPPORTED),
                }
            }
        }
        if !owned { return Err(BAD); }
        Ok(())
    }
}

fn valid_char(c: u8) -> bool {
    (0x20..=0x7e).contains(&c) && !b"\"*/:<>?\\|".contains(&c)
}

/// Directory entries may cross sectors and fragmented cluster boundaries.
struct Entries {
    stream: Stream,
    position: u64,
    cluster: u32,
    sector: Sector,
}
impl Entries {
    fn new(stream: Stream) -> Self {
        Self { stream, position: 0, cluster: stream.first, sector: [0; 512] }
    }
    fn next<D: Disk>(&mut self, fs: &Exfat, disk: &mut D) -> Result<Option<Entry>, i64> {
        if self.position == self.stream.size { return Ok(None); }
        let inside = self.position % fs.cluster_bytes();
        if self.position != 0 && inside == 0 {
            self.cluster = if self.stream.consecutive { self.cluster + 1 } else { fs.next_cluster(disk, self.cluster)? };
        }
        let at = (inside % 512) as usize;
        if at == 0 { disk.read(fs.cluster_lba(self.cluster)? + inside / 512, &mut self.sector)?; }
        self.position += 32;
        Ok(Some(self.sector[at..at + 32].try_into().unwrap()))
    }
    fn skip<D: Disk>(&mut self, fs: &Exfat, disk: &mut D, count: u8) -> Result<(), i64> {
        for _ in 0..count { self.next(fs, disk)?.ok_or(BAD)?; }
        Ok(())
    }
}

#[cfg(test)]
#[path = "exfat_tests.rs"]
mod tests;
