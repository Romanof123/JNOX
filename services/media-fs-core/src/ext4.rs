//! Clean ext4 filesystems with 32-bit group descriptors, linear directories,
//! and up to four in-inode extents. All disk reads use the mounted geometry.
//! Layout: https://docs.kernel.org/filesystems/ext4/
use crate::Disk;

const BAD: i64 = -74;
const UNSUPPORTED: i64 = -95;
const SECTOR: usize = 512;
const DIRECTORY: u16 = 0x4000;
const REGULAR: u16 = 0x8000;
const EXTENTS: u32 = 0x80000;
const MAX_DIR_BLOCKS: u64 = 64;

fn le16(bytes: &[u8], offset: usize) -> u16 {
    u16::from_le_bytes([bytes[offset], bytes[offset + 1]])
}

fn le32(bytes: &[u8], offset: usize) -> u32 {
    u32::from_le_bytes(bytes[offset..offset + 4].try_into().unwrap())
}

/// A cache local to one lookup. It never carries data between mounts or calls.
struct Reader<'a, D> {
    disk: &'a mut D,
    sectors: u64,
    cached: Option<u64>,
    buffer: [u8; SECTOR],
}

impl<'a, D: Disk> Reader<'a, D> {
    fn new(disk: &'a mut D, sectors: u64) -> Self {
        Self { disk, sectors, cached: None, buffer: [0; SECTOR] }
    }

    fn copy(&mut self, mut address: u64, mut out: &mut [u8]) -> Result<(), i64> {
        while !out.is_empty() {
            let lba = address / SECTOR as u64;
            if lba >= self.sectors { return Err(BAD); }
            if self.cached != Some(lba) {
                self.disk.read(lba, &mut self.buffer)?;
                self.cached = Some(lba);
            }
            let start = (address % SECTOR as u64) as usize;
            let count = out.len().min(SECTOR - start);
            out[..count].copy_from_slice(&self.buffer[start..start + count]);
            out = &mut out[count..];
            address += count as u64;
        }
        Ok(())
    }

    fn allocated(&mut self, bitmap: u64, bit: u64) -> Result<(), i64> {
        let mut byte = [0];
        self.copy(bitmap + bit / 8, &mut byte)?;
        if byte[0] & (1 << (bit % 8)) == 0 { Err(BAD) } else { Ok(()) }
    }
}

pub struct Ext4 {
    block_size: u64,
    blocks: u64,
    first_block: u64,
    blocks_per_group: u64,
    inodes: u64,
    inodes_per_group: u64,
    inode_size: u64,
    groups: u64,
    first_unreserved_inode: u64,
}

struct Group {
    start: u64,
    data_start: u64,
    block_bitmap: u64,
    inode_bitmap: u64,
    inode_table: core::ops::Range<u64>,
}

#[derive(Clone, Copy, Default)]
struct Extent {
    logical: u64,
    physical: u64,
    length: u64,
    unwritten: bool,
}

struct Inode {
    kind: u16,
    size: u64,
    may_overwrite: bool,
    extents: [Extent; 4],
}

impl Inode {
    fn block(&self, logical: u64) -> Option<u64> {
        let extent = self.extents.iter().find(|extent|
            (extent.logical..extent.logical + extent.length).contains(&logical))?;
        if extent.unwritten { None } else { Some(extent.physical + logical - extent.logical) }
    }
}

impl Ext4 {
    pub fn mount<D: Disk>(disk: &mut D) -> Result<Self, i64> {
        if disk.sectors() <= 2 { return Err(BAD); }
        let mut sb = [0u8; SECTOR];
        disk.read(2, &mut sb)?;
        if le16(&sb, 0x38) != 0xef53 { return Err(BAD); }
        // Disallow journals requiring replay, indexed directories, 64-bit or
        // relocated metadata, and unverified checksum/inode encodings.
        if le32(&sb, 0x4c) != 1 || le16(&sb, 0x3a) != 1 || le32(&sb, 0xe8) != 0
            || le32(&sb, 0x5c) != 0 || le32(&sb, 0x60) != 0x42
            || le32(&sb, 0x64) & !0x2 != 0 {
            return Err(UNSUPPORTED);
        }
        let shift = le32(&sb, 0x18);
        if shift > 2 { return Err(UNSUPPORTED); }
        let bs = 1024u64 << shift;
        let first = u64::from(le32(&sb, 0x14));
        let blocks = u64::from(le32(&sb, 0x04));
        let bpg = u64::from(le32(&sb, 0x20));
        let ipg = u64::from(le32(&sb, 0x28));
        let inodes = u64::from(le32(&sb, 0x00));
        let inode_size = u64::from(le16(&sb, 0x58));
        if first != u64::from(bs == 1024) || blocks <= first + 2
            || blocks * (bs / SECTOR as u64) > disk.sectors()
            || le32(&sb, 0x1c) != shift || u64::from(le32(&sb, 0x24)) != bpg
            || bpg == 0 || bpg > bs * 8 || ipg == 0 || ipg > bs * 8 || inodes < 2
            || !inode_size.is_power_of_two() || !(128..=bs).contains(&inode_size) {
            return Err(BAD);
        }
        let groups = (blocks - first).div_ceil(bpg);
        if inodes != groups * ipg || le16(&sb, 0xce) != 0 { return Err(BAD); }
        let fs = Self { block_size: bs, blocks, first_block: first, blocks_per_group: bpg,
            inodes, inodes_per_group: ipg, inode_size, groups,
            first_unreserved_inode: u64::from(le32(&sb, 0x54)) };
        let mut reader = Reader::new(disk, blocks * (bs / SECTOR as u64));
        if fs.inode(&mut reader, 2)?.kind != DIRECTORY { return Err(BAD); }
        Ok(fs)
    }

    fn group<D: Disk>(&self, io: &mut Reader<D>, index: u64) -> Result<Group, i64> {
        if index >= self.groups { return Err(BAD); }
        let mut desc = [0u8; 32];
        let bs = self.block_size;
        let start = self.first_block + index * self.blocks_per_group;
        let end = (start + self.blocks_per_group).min(self.blocks);
        // The selected non-sparse layout has a superblock and descriptor
        // backup at the start of every group. resize_inode is disabled.
        let data_start = start + 1 + (self.groups * 32).div_ceil(bs);
        if data_start >= end { return Err(BAD); }
        io.copy((self.first_block + 1) * bs + index * 32, &mut desc)?;
        let block_bitmap = u64::from(le32(&desc, 0));
        let inode_bitmap = u64::from(le32(&desc, 4));
        let table = u64::from(le32(&desc, 8));
        let inode_table = table..table + (self.inodes_per_group * self.inode_size).div_ceil(bs);
        let range = data_start..end;
        if !range.contains(&block_bitmap) || !range.contains(&inode_bitmap)
            || !range.contains(&table) || inode_table.end > end
            || block_bitmap == inode_bitmap || inode_table.contains(&block_bitmap)
            || inode_table.contains(&inode_bitmap) {
            return Err(BAD);
        }
        Ok(Group { start, data_start, block_bitmap, inode_bitmap, inode_table })
    }

    fn data_block<D: Disk>(&self, io: &mut Reader<D>, block: u64) -> Result<(), i64> {
        if block < self.first_block || block >= self.blocks { return Err(BAD); }
        let group = self.group(io, (block - self.first_block) / self.blocks_per_group)?;
        if block < group.data_start || block == group.block_bitmap || block == group.inode_bitmap
            || group.inode_table.contains(&block) {
            return Err(BAD);
        }
        io.allocated(group.block_bitmap * self.block_size, block - group.start)
    }

    fn inode<D: Disk>(&self, io: &mut Reader<D>, number: u64) -> Result<Inode, i64> {
        if number == 0 || number > self.inodes { return Err(BAD); }
        let index = (number - 1) % self.inodes_per_group;
        let group = self.group(io, (number - 1) / self.inodes_per_group)?;
        io.allocated(group.inode_bitmap * self.block_size, index)?;
        let mut raw = [0u8; 128];
        io.copy(group.inode_table.start * self.block_size + index * self.inode_size, &mut raw)?;
        let mode = le16(&raw, 0);
        let kind = mode & 0xf000;
        if kind != REGULAR && kind != DIRECTORY { return Err(UNSUPPORTED); }
        if le32(&raw, 0x14) != 0 || le16(&raw, 0x1a) == 0 { return Err(BAD); }
        // The mount profile excludes the ext_attr feature and external ACL
        // blocks. Such a pointer must never alias writable file data.
        if le32(&raw, 0x68) != 0 || le16(&raw, 0x76) != 0 { return Err(BAD); }
        let size = u64::from(le32(&raw, 4)) | (u64::from(le32(&raw, 0x6c)) << 32);
        if size.div_ceil(self.block_size) > 1u64 << 32 { return Err(BAD); }
        let flags = le32(&raw, 0x20);
        // sync, immutable, append, nodump, noatime, dirsync and topdir do not
        // change the byte representation or require a different lookup path.
        if flags & !(EXTENTS | 0x0003_00f8) != 0 { return Err(UNSUPPORTED); }
        if kind == DIRECTORY {
            if size == 0 || size % self.block_size != 0 { return Err(BAD); }
            if size / self.block_size > MAX_DIR_BLOCKS { return Err(UNSUPPORTED); }
        }
        let may_overwrite = mode & 0o222 != 0 && mode & 0o6000 == 0 && flags & 0x30 == 0
            && le16(&raw, 0x1a) == 1;
        let mut inode = Inode { kind, size, may_overwrite, extents: [Extent::default(); 4] };
        let tree = &raw[0x28..0x64];
        if flags & EXTENTS == 0 {
            if size == 0 && tree.iter().all(|&b| b == 0) { return Ok(inode); }
            return Err(UNSUPPORTED);
        }
        if le16(tree, 0) != 0xf30a { return Err(BAD); }
        if le16(tree, 6) != 0 { return Err(UNSUPPORTED); }
        let entries = usize::from(le16(tree, 2));
        if le16(tree, 4) != 4 || entries > 4 { return Err(BAD); }
        let mut logical_end = 0;
        for (record, slot) in tree[12..].chunks_exact(12).zip(&mut inode.extents).take(entries) {
            let logical = u64::from(le32(record, 0));
            let encoded_len = le16(record, 4);
            let unwritten = encoded_len > 32768;
            let length = u64::from(if unwritten { encoded_len - 32768 } else { encoded_len });
            let physical = (u64::from(le16(record, 6)) << 32) | u64::from(le32(record, 8));
            if length == 0 || logical < logical_end || logical + length > 1u64 << 32
                || physical <= self.first_block || physical + length > self.blocks {
                return Err(BAD);
            }
            logical_end = logical + length;
            *slot = Extent { logical, physical, length, unwritten };
        }
        for (i, extent) in inode.extents[..entries].iter().enumerate() {
            if inode.extents[..i].iter().any(|prior| prior.physical < extent.physical + extent.length
                && extent.physical < prior.physical + prior.length) { return Err(BAD); }
        }
        Ok(inode)
    }

    fn lookup<D: Disk>(&self, io: &mut Reader<D>, directory: &Inode, name: &[u8])
        -> Result<(u64, u8), i64>
    {
        let mut found = None;
        let bs = self.block_size;
        for logical in 0..directory.size / bs {
            let block = directory.block(logical).ok_or(BAD)?;
            self.data_block(io, block)?;
            let base = block * bs;
            let mut pos = 0;
            while pos < bs {
                if bs - pos < 8 { return Err(BAD); }
                let mut entry = [0u8; 8];
                io.copy(base + pos, &mut entry)?;
                let inode = u64::from(le32(&entry, 0));
                let span = u64::from(le16(&entry, 4));
                let len = usize::from(entry[6]);
                if span < 8 || span % 4 != 0 || span > bs - pos || 8 + len as u64 > span
                    || inode > self.inodes { return Err(BAD); }
                if inode != 0 {
                    if entry[7] > 7 || len == 0 { return Err(BAD); }
                    if len == name.len() {
                        let mut candidate = [0u8; 255];
                        io.copy(base + pos + 8, &mut candidate[..len])?;
                        if &candidate[..len] == name && found.replace((inode, entry[7])).is_some() {
                            return Err(BAD);
                        }
                    }
                }
                pos += span;
            }
        }
        found.ok_or(-2)
    }

    fn find_file<D: Disk>(&self, io: &mut Reader<D>, components: &[&[u8]]) -> Result<(u64, Inode), i64> {
        if components.is_empty() { return Err(-21); }
        if components.len() > 8 { return Err(-22); }
        let mut number = 2;
        let mut inode = self.inode(io, number)?;
        for name in components {
            if name.is_empty() || name.len() > 255 || *name == b"." || *name == b".."
                || name.contains(&b'/') || name.contains(&0) { return Err(-22); }
            if inode.kind != DIRECTORY { return Err(-20); }
            let (next, hint) = self.lookup(io, &inode, name)?;
            number = next;
            inode = self.inode(io, number)?;
            if hint != 0 && hint != (if inode.kind == DIRECTORY { 2 } else { 1 }) {
                return Err(BAD);
            }
        }
        if inode.kind != REGULAR { return Err(-21); }
        Ok((number, inode))
    }

    pub fn read_at<D: Disk>(&self, disk: &mut D, components: &[&[u8]], offset: u64,
        out: &mut [u8]) -> Result<(u64, usize), i64>
    {
        if out.len() > SECTOR { return Err(-22); }
        let mut io = Reader::new(disk, self.blocks * (self.block_size / SECTOR as u64));
        let (_, inode) = self.find_file(&mut io, components)?;
        let count = inode.size.saturating_sub(offset).min(out.len() as u64) as usize;
        let mut staged = [0u8; SECTOR];
        let mut done = 0;
        while done < count {
            let pos = offset + done as u64;
            let within = pos % self.block_size;
            let n = (count - done).min((self.block_size - within) as usize);
            if let Some(block) = inode.block(pos / self.block_size) {
                self.data_block(&mut io, block)?;
                io.copy(block * self.block_size + within, &mut staged[done..done + n])?;
            }
            done += n;
        }
        out[..count].copy_from_slice(&staged[..count]);
        Ok((inode.size, count))
    }

    /// Writes through the native block owner may only touch an initialized,
    /// uniquely owned data block. The allocation bitmap alone cannot reveal
    /// two inodes cross-linked to one physical extent.
    fn check_owner<D: Disk>(&self, io: &mut Reader<D>, owner: u64, block: u64) -> Result<(), i64> {
        if self.first_unreserved_inode != 11 || self.groups > 32 { return Err(UNSUPPORTED); }
        let bs = self.block_size;
        for group_index in 0..self.groups {
            let group = self.group(io, group_index)?;
            let inode_base = group_index * self.inodes_per_group + 1;
            let bitmap_bytes = self.inodes_per_group.div_ceil(8);
            let mut bitmap = [0; SECTOR];
            for start in (0..bitmap_bytes).step_by(SECTOR) {
                let count = (bitmap_bytes - start).min(SECTOR as u64) as usize;
                io.copy(group.inode_bitmap * bs + start, &mut bitmap[..count])?;
                for (j, &bits) in bitmap[..count].iter().enumerate() {
                    let mut used = bits;
                    while used != 0 {
                        let local = (start + j as u64) * 8 + u64::from(used.trailing_zeros());
                        used &= used - 1;
                        if local >= self.inodes_per_group { continue; }
                        let number = inode_base + local;
                        if number == owner { continue; }
                        if number < self.first_unreserved_inode && number != 2 {
                            // No bad-block list, journal, quota or resize inode
                            // block mappings are supported by this write profile.
                            let mut reserved = [0u8; 128];
                            io.copy(group.inode_table.start * bs + local * self.inode_size, &mut reserved)?;
                            if le32(&reserved, 0x1c) != 0 || le32(&reserved, 0x68) != 0
                                || reserved[0x28..0x64].iter().any(|&b| b != 0) {
                                return Err(UNSUPPORTED);
                            }
                            continue;
                        }
                        let inode = self.inode(io, number)?;
                        if inode.extents.iter().any(|e| (e.physical..e.physical + e.length).contains(&block)) {
                            return Err(BAD);
                        }
                    }
                }
            }
        }
        Ok(())
    }

    pub fn writable_sector<D: Disk>(&self, disk: &mut D, components: &[&[u8]], file_sector: u64)
        -> Result<(u64, u64), i64>
    {
        let mut io = Reader::new(disk, self.blocks * (self.block_size / SECTOR as u64));
        let (number, inode) = self.find_file(&mut io, components)?;
        if !inode.may_overwrite { return Err(-13); }
        if file_sector >= inode.size.div_ceil(SECTOR as u64) { return Err(-34); }
        let sectors_per_block = self.block_size / SECTOR as u64;
        let physical = inode.block(file_sector / sectors_per_block).ok_or(UNSUPPORTED)?;
        self.data_block(&mut io, physical)?;
        self.check_owner(&mut io, number, physical)?;
        Ok((inode.size, physical * sectors_per_block + file_sector % sectors_per_block))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const BS: usize = 1024;
    const ROOT: usize = 5 * BS + 128;
    const FILE: usize = 6 * BS + 3 * 128;
    struct Image([u8; 32 * BS]);

    impl Disk for Image {
        fn sectors(&self) -> u64 { (self.0.len() / SECTOR) as u64 }
        fn read(&mut self, lba: u64, out: &mut [u8; SECTOR]) -> Result<(), i64> {
            let start = usize::try_from(lba).unwrap() * SECTOR;
            out.copy_from_slice(self.0.get(start..start + SECTOR).ok_or(BAD)?);
            Ok(())
        }
    }

    impl Image {
        fn put16(&mut self, at: usize, value: u16) {
            self.0[at..at + 2].copy_from_slice(&value.to_le_bytes());
        }
        fn put32(&mut self, at: usize, value: u32) {
            self.0[at..at + 4].copy_from_slice(&value.to_le_bytes());
        }
        fn ino(&mut self, at: usize, kind: u16, size: u32, count: u16) {
            self.put16(at, kind);
            self.put32(at + 4, size);
            self.put16(at + 26, 1);
            self.put32(at + 32, EXTENTS);
            self.put16(at + 40, 0xf30a);
            self.put16(at + 42, count);
            self.put16(at + 44, 4);
        }
        fn extent(&mut self, at: usize, logical: u32, physical: u32, len: u16) {
            self.put32(at, logical);
            self.put16(at + 4, len);
            self.put32(at + 8, physical);
        }
        fn fixture() -> Self {
            let mut d = Image([0; 32 * BS]);
            d.put32(BS, 16);
            d.put32(BS + 4, 32);
            d.put32(BS + 20, 1);
            d.put32(BS + 32, 32);
            d.put32(BS + 36, 32);
            d.put32(BS + 40, 16);
            d.put16(BS + 56, 0xef53);
            d.put16(BS + 58, 1);
            d.put32(BS + 76, 1);
            d.put32(BS + 84, 11);
            d.put16(BS + 88, 128);
            d.put32(BS + 96, 0x42);
            d.put32(2 * BS, 3);
            d.put32(2 * BS + 4, 4);
            d.put32(2 * BS + 8, 5);
            d.put16(3 * BS, 0x03ff);
            d.put16(4 * BS, 0x0802);
            d.ino(ROOT, DIRECTORY, BS as u32, 1);
            d.extent(ROOT + 52, 0, 7, 1);
            d.ino(FILE, REGULAR | 0o644, 3500, 3);
            d.extent(FILE + 52, 0, 8, 1);
            d.extent(FILE + 64, 2, 9, 1);
            d.extent(FILE + 76, 3, 10, 0x8001);
            for (at, ino, span, kind, name) in [
                (0, 2, 12, 2, b".".as_slice()),
                (12, 2, 12, 2, b"..".as_slice()),
                (24, 12, (BS - 24) as u16, 1, b"payload".as_slice()),
            ] {
                let at = 7 * BS + at;
                d.put32(at, ino);
                d.put16(at + 4, span);
                d.0[at + 6] = name.len() as u8;
                d.0[at + 7] = kind;
                d.0[at + 8..at + 8 + name.len()].copy_from_slice(name);
            }
            d.0[8 * BS..9 * BS].fill(0x71);
            d.0[9 * BS..10 * BS].fill(0x89);
            d.0[10 * BS..11 * BS].fill(0xab);
            d
        }
    }

    #[test]
    fn sparse_and_unwritten_blocks_do_not_expose_disk_bytes() {
        let mut disk = Image::fixture();
        let fs = Ext4::mount(&mut disk).unwrap();
        let mut out = [0x99; 32];
        let path = &[b"payload".as_slice()];
        assert_eq!(fs.read_at(&mut disk, path, 1016, &mut out), Ok((3500, 32)));
        assert_eq!(&out[..8], &[0x71; 8]);
        assert_eq!(&out[8..], &[0; 24]);
        assert_eq!(fs.read_at(&mut disk, path, 2048, &mut out), Ok((3500, 32)));
        assert_eq!(out, [0x89; 32]);
        assert_eq!(fs.read_at(&mut disk, path, 3497, &mut out), Ok((3500, 3)));
        assert_eq!(&out[..3], &[0; 3]);
        assert_eq!(&out[3..], &[0x89; 29]);
        assert_eq!(fs.read_at(&mut disk, path, u64::MAX, &mut out), Ok((3500, 0)));
    }

    #[test]
    fn invalid_directory_allocation_or_extent_returns_no_bytes() {
        for (offset, replacement) in [
            (7 * BS + 24 + 4, 0u32),          // Zero-length last directory entry
            (FILE + 52 + 8, 5),                // Extent points into inode table
            (FILE + 52 + 8, 31),               // Last block is unallocated
            (FILE + 64 + 8, 8),                // Two extents share a block
            (4 * BS, 2),                       // Directory references an unallocated inode
        ] {
            let mut disk = Image::fixture();
            let fs = Ext4::mount(&mut disk).unwrap();
            disk.put32(offset, replacement);
            let mut out = [0x9a; 12];
            assert_eq!(fs.read_at(&mut disk, &[b"payload"], 0, &mut out), Err(BAD));
            assert_eq!(out, [0x9a; 12]);
        }
    }

    #[test]
    fn unsupported_features_or_invalid_geometry_block_mount() {
        for (offset, value, error) in [
            (BS + 96, 0x46u32, UNSUPPORTED),   // Journal recovery required
            (BS + 100, 0x400, UNSUPPORTED),    // metadata_csum
            (BS + 4, 33, BAD),                 // Geometry larger than disk
            (2 * BS + 8, 3, BAD),              // Inode table over bitmap
        ] {
            let mut disk = Image::fixture();
            disk.put32(offset, value);
            assert!(matches!(Ext4::mount(&mut disk), Err(e) if e == error));
        }
    }

    #[test]
    fn writable_sectors_require_initialized_extents_and_a_unique_regular_owner() {
        let path = &[b"payload".as_slice()];
        let mut disk = Image::fixture();
        let fs = Ext4::mount(&mut disk).unwrap();
        assert_eq!(fs.writable_sector(&mut disk, path, 1), Ok((3500, 17)));
        assert_eq!(fs.writable_sector(&mut disk, path, 4), Ok((3500, 18)));
        assert_eq!(fs.writable_sector(&mut disk, path, 2), Err(UNSUPPORTED)); // hole
        assert_eq!(fs.writable_sector(&mut disk, path, 6), Err(UNSUPPORTED)); // unwritten
        assert_eq!(fs.writable_sector(&mut disk, path, u64::MAX), Err(-34));
        disk.put32(FILE + 32, EXTENTS | 0x10);
        assert_eq!(fs.writable_sector(&mut disk, path, 0), Err(-13));
        disk.put32(FILE + 32, EXTENTS | 0x20);
        assert_eq!(fs.writable_sector(&mut disk, path, 0), Err(-13));
        disk.put32(FILE + 32, EXTENTS);
        disk.put16(FILE, REGULAR | 0o444);
        assert_eq!(fs.writable_sector(&mut disk, path, 0), Err(-13));
        disk.put16(FILE, REGULAR | 0o644);
        disk.put32(FILE + 52 + 8, 7); // Root directory owns this block.
        assert_eq!(fs.writable_sector(&mut disk, path, 0), Err(BAD));
        disk.put32(FILE + 52 + 8, 8);
        disk.put16(4 * BS, 0x1802); // New allocated inode 13 also references block 8.
        disk.ino(FILE + 128, REGULAR | 0o644, 512, 1);
        disk.extent(FILE + 128 + 52, 0, 8, 1);
        assert_eq!(fs.writable_sector(&mut disk, path, 0), Err(BAD));
    }
}
