use super::*;

struct Image([Sector; 12]);
impl Disk for Image {
    fn sectors(&self) -> u64 { self.0.len() as u64 }
    fn read(&mut self, lba: u64, out: &mut Sector) -> Result<(), i64> {
        out.copy_from_slice(self.0.get(lba as usize).ok_or(BAD)?);
        Ok(())
    }
}

fn dirent(sector: &mut Sector, start: usize, name: &[u8], stream: Stream) {
    let entries = &mut sector[start..start + 96];
    entries.fill(0);
    entries[0] = 0x85;
    entries[1] = 2;
    entries[4] = if stream.directory { 0x10 } else { 0x20 };
    if stream.read_only { entries[4] |= 1; }
    entries[32] = 0xc0;
    entries[33] = if stream.consecutive { 3 } else { 1 };
    entries[35] = name.len() as u8;
    let mut hash = 0u16;
    for (n, byte) in name.iter().enumerate() {
        hash = hash.rotate_right(1).wrapping_add(u16::from(byte.to_ascii_uppercase())).rotate_right(1);
        entries[66 + 2 * n] = *byte;
    }
    entries[36..38].copy_from_slice(&hash.to_le_bytes());
    entries[40..48].copy_from_slice(&stream.valid.to_le_bytes());
    entries[52..56].copy_from_slice(&stream.first.to_le_bytes());
    entries[56..64].copy_from_slice(&stream.size.to_le_bytes());
    entries[64] = 0xc1;
    let mut checksum = 0u16;
    for (index, &byte) in entries.iter().enumerate() {
        if index != 2 && index != 3 {
            checksum = checksum.rotate_right(1).wrapping_add(u16::from(byte));
        }
    }
    entries[2..4].copy_from_slice(&checksum.to_le_bytes());
}

// Heap maps cluster N to sector N. Directory at 4 points to child directory 5.
// Fragmented file uses 6,8; contiguous file uses 6,7 despite different FAT entries.
fn fixture(consecutive: bool) -> (Exfat, Image) {
    let bitmap = Stream { first: 2, size: 2, valid: 2, consecutive: false, directory: false, read_only: false };
    let upcase = Stream { first: 3, size: 256, valid: 256, ..bitmap };
    let root = Stream { first: 4, size: 512, valid: 512, directory: true, ..bitmap };
    let child = Stream { first: 5, consecutive: true, ..root };
    let file = Stream { first: 6, size: 800, valid: 514, consecutive, directory: false, read_only: false };
    let fs = Exfat { fat: 1, heap: 2, clusters: 10, sectors_per_cluster: 1, root, bitmap, upcase };
    let mut image = Image([[0; 512]; 12]);
    for (n, next) in [(4usize, END), (6, 8), (8, END)] {
        image.0[1][n * 4..n * 4 + 4].copy_from_slice(&next.to_le_bytes());
    }
    image.0[2][0] = 0xff;
    dirent(&mut image.0[4], 0, b"Docs", child);
    dirent(&mut image.0[5], 0, b"Data.Bin", file);
    image.0[6].fill(0x11);
    image.0[7].fill(0x22);
    image.0[8].fill(0x33);
    (fs, image)
}

#[test]
fn follows_both_allocation_modes_and_zeroes_uninitialized_tail() {
    for (consecutive, second) in [(true, 0x22), (false, 0x33)] {
        let (fs, mut disk) = fixture(consecutive);
        let mut buf = [0xff; 7];
        let path: &[&[u8]] = &[b"DOCS", b"data.bin"];
        assert_eq!(fs.read_at(&mut disk, path, 510, &mut buf), Ok((800, 7)));
        assert_eq!(buf, [0x11, 0x11, second, second, 0, 0, 0]);
        assert_eq!(fs.read_at(&mut disk, path, 800, &mut buf), Ok((800, 0)));
    }
}

#[test]
fn refuses_directory_checksum_free_cluster_and_cyclic_chain() {
    let path: &[&[u8]] = &[b"Docs", b"Data.Bin"];
    for failure in 0..3 {
        let (fs, mut image) = fixture(false);
        match failure {
            0 => image.0[5][2] ^= 1,
            1 => image.0[2][0] &= !(1 << (8 - 2)),
            _ => image.0[1][32..36].copy_from_slice(&6u32.to_le_bytes()),
        }
        assert_eq!(fs.read_at(&mut image, path, 0, &mut [0u8; 4]), Err(BAD));
    }
}

#[test]
fn refuses_streams_claiming_system_or_directory_sectors() {
    let path: &[&[u8]] = &[b"Docs", b"Data.Bin"];
    for first in [2, 3, 4, 5] {
        let (fs, mut image) = fixture(true);
        let overlapping = Stream { first, size: 512, valid: 512, consecutive: true, directory: false, read_only: false };
        dirent(&mut image.0[5], 0, b"Data.Bin", overlapping);
        assert_eq!(fs.read_at(&mut image, path, 0, &mut [0u8; 4]), Err(BAD));
    }
}

#[test]
fn write_mapping_requires_initialized_writable_in_range_file_data() {
    let path: &[&[u8]] = &[b"Docs", b"Data.Bin"];
    let file = Stream { first: 6, size: 800, valid: 800, consecutive: false, directory: false, read_only: false };
    let (fs, mut image) = fixture(false);
    assert_eq!(fs.writable_sector(&mut image, path, 0), Err(UNSUPPORTED));
    dirent(&mut image.0[5], 0, b"Data.Bin", file);
    assert_eq!(fs.writable_sector(&mut image, path, 0), Ok((800, 6)));
    assert_eq!(fs.writable_sector(&mut image, path, 1), Ok((800, 8)));
    assert_eq!(fs.writable_sector(&mut image, path, 2), Err(-34));
    dirent(&mut image.0[5], 0, b"Data.Bin", Stream { read_only: true, ..file });
    assert_eq!(fs.writable_sector(&mut image, path, 0), Err(-13));
}

#[test]
fn write_mapping_refuses_clusters_claimed_by_other_files_or_directories() {
    let path: &[&[u8]] = &[b"Docs", b"Data.Bin"];
    let file = Stream { first: 6, size: 800, valid: 800, consecutive: true, directory: false, read_only: false };
    for directory in [false, true] {
        let (fs, mut image) = fixture(true);
        dirent(&mut image.0[5], 0, b"Data.Bin", file);
        // The second cluster of Data.Bin is shared with an unrelated root entry.
        dirent(&mut image.0[4], 96, b"Other", Stream { first: 7, size: 512, valid: 512, directory, ..file });
        assert_eq!(fs.writable_sector(&mut image, path, 1), Err(BAD));
    }
}
