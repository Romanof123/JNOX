use super::*;

#[path = "dos_fat_tests.rs"]
mod dos;

const FAT: u64 = 32;
const DATA: u64 = FAT + 2 * 512;
const SECTORS: u64 = DATA + 65_525;
const FILE: &[&[u8]] = &[b"docs", b"file.bin"];

// Sparse virtual disk with a real FAT32 cluster count and a fragmented file.
struct Image {
    boot: [u8; 512],
    tables: [[u8; 512]; 2],
    root: [u8; 512],
    directory: [u8; 512],
}

fn word(bytes: &mut [u8], at: usize, n: u32) {
    bytes[at..at + 4].copy_from_slice(&n.to_le_bytes());
}

fn entry(buf: &mut [u8], name: &[u8; 11], attr: u8, cluster: u16, size: u32) {
    buf[..11].copy_from_slice(name);
    buf[11] = attr;
    buf[26..28].copy_from_slice(&cluster.to_le_bytes());
    word(buf, 28, size);
}

impl Image {
    fn new() -> Self {
        let mut boot = [0u8; 512];
        boot[11..13].copy_from_slice(&512u16.to_le_bytes());
        boot[13] = 1;
        boot[14] = FAT as u8;
        boot[16] = 2;
        boot[21] = 0xf8;
        word(&mut boot, 32, SECTORS as u32);
        word(&mut boot, 36, 512);
        word(&mut boot, 44, 2);
        boot[510..].copy_from_slice(&[0x55, 0xaa]);
        let mut fat = [0; 512];
        for (i, value) in [(0, EOC), (1, MASK), (2, EOC), (3, EOC), (4, 6), (6, EOC)] {
            word(&mut fat, i * 4, value);
        }
        let mut root = [0; 512];
        let mut directory = [0; 512];
        entry(&mut root, b"DOCS       ", 0x10, 3, 0);
        entry(&mut directory, b"FILE    BIN", 0x20, 4, 528);
        entry(&mut directory[32..], b"EMPTY   TXT", 0x20, 0, 0);
        Self { boot, tables: [fat, fat], root, directory }
    }
    fn link(&mut self, cluster: usize, dest: u32) {
        for fat in &mut self.tables { word(fat, cluster * 4, dest); }
    }
}

impl Disk for Image {
    fn sectors(&self) -> u64 { SECTORS }
    fn read(&mut self, lba: u64, out: &mut [u8; 512]) -> Result<(), i64> {
        assert!(lba < SECTORS);
        *out = match lba {
            0 => self.boot,
            FAT => self.tables[0],
            x if x == FAT + 512 => self.tables[1],
            DATA => self.root,
            x if x == DATA + 1 => self.directory,
            x if x == DATA + 2 => [0x31; 512],
            x if x == DATA + 4 => [0x74; 512],
            _ => [0; 512],
        };
        Ok(())
    }
}

#[test]
fn fragmented_nested_file_offset_eof_and_empty_file() {
    let mut d = Image::new();
    let fs = Fat32::mount(&mut d).unwrap();
    let mut buf = [0x18; 80];
    assert_eq!(fs.read_at(&mut d, FILE, 500, &mut buf), Ok((528, 28)));
    assert_eq!(&buf[..12], &[0x31; 12]);
    assert_eq!(&buf[12..28], &[0x74; 16]);
    assert_eq!(&buf[28..], &[0x18; 52]);
    assert_eq!(fs.read_at(&mut d, FILE, u64::MAX, &mut buf), Ok((528, 0)));
    assert_eq!(fs.read_at(&mut d, &[b"DOCS", b"empty.txt"], 0, &mut buf), Ok((0, 0)));
    assert_eq!(fs.read_at(&mut d, &[b"DOCS"], 0, &mut buf), Err(-21));
}

#[test]
fn rejects_broken_file_chain_without_copying_partial_bytes() {
    for (cluster, value) in [(4, EOC), (4, 0), (4, 1), (4, 0x0fff_fff7),
                             (4, 65_527), (4, 4), (6, 4), (6, 7)] {
        let mut d = Image::new();
        d.link(cluster, value);
        let fs = Fat32::mount(&mut d).unwrap();
        let mut buf = [0xa5; 512];
        assert_eq!(fs.read_at(&mut d, FILE, 0, &mut buf), Err(BAD));
        assert_eq!(buf, [0xa5; 512]);
    }
}

#[test]
fn directory_cycles_and_duplicate_aliases_are_rejected() {
    let mut d = Image::new();
    let fs = Fat32::mount(&mut d).unwrap();
    d.link(2, 2);
    assert_eq!(fs.read_at(&mut d, FILE, 0, &mut [0; 2]), Err(BAD));
    d.link(2, EOC);
    d.directory.copy_within(..32, 64);
    assert_eq!(fs.read_at(&mut d, FILE, 0, &mut [0; 2]), Err(BAD));
}

#[test]
fn active_table_selection_mirror_and_clean_bits() {
    let mut d = Image::new();
    word(&mut d.tables[0], 4 * 4, 0);
    let fs = Fat32::mount(&mut d).unwrap();
    assert_eq!(fs.read_at(&mut d, FILE, 0, &mut []), Err(BAD));
    d.boot[40] = 0x81;
    let fs = Fat32::mount(&mut d).unwrap();
    assert_eq!(fs.read_at(&mut d, FILE, 0, &mut []), Ok((528, 0)));
    for flag in [0x0800_0000, 0x0400_0000] {
        word(&mut d.tables[1], 4, MASK & !flag);
        assert_eq!(Fat32::mount(&mut d).err(), Some(BAD));
    }
}

#[test]
fn geometry_must_fit_the_table_and_backing_device() {
    let mut d = Image::new();
    word(&mut d.boot, 32, SECTORS as u32 + 1);
    assert_eq!(Fat32::mount(&mut d).err(), Some(BAD));
    word(&mut d.boot, 32, SECTORS as u32);
    word(&mut d.boot, 36, 500);
    assert_eq!(Fat32::mount(&mut d).err(), Some(BAD));
}

#[test]
fn writable_mapping_requires_unique_data_clusters_and_mutable_attribute() {
    let mut d = Image::new();
    let fs = Fat32::mount(&mut d).unwrap();
    assert_eq!(fs.writable_sector(&mut d, FILE, 0), Ok((528, DATA + 2)));
    assert_eq!(fs.writable_sector(&mut d, FILE, 1), Ok((528, DATA + 4)));
    assert_eq!(fs.writable_sector(&mut d, FILE, 2), Err(-34));
    d.directory[11] |= 1;
    assert_eq!(fs.writable_sector(&mut d, FILE, 0), Err(-13));
    d.directory[11] &= !1;
    entry(&mut d.directory[64..], b"SIDE    BIN", 0x20, 6, 512);
    assert_eq!(fs.writable_sector(&mut d, FILE, 1), Err(BAD));
    entry(&mut d.directory[..], b"FILE    BIN", 0x20, 2, 512);
    assert_eq!(fs.writable_sector(&mut d, FILE, 0), Err(BAD)); // directory cluster
}
