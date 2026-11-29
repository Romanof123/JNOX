extern crate std;

use crate::{Disk, Format, Media};
use super::entry;
use std::{collections::BTreeMap, vec::Vec};

const PATH: &[u8] = b"/media/docs/file.bin";
type Sector = [u8; 512];

#[derive(Clone, Copy)]
enum Width { Twelve, Sixteen }

impl Width {
    fn format(self) -> Format {
        let name: &[u8] = match self { Self::Twelve => b"fat12", Self::Sixteen => b"fat16" };
        Format::from_name(name).unwrap()
    }

    fn end(self) -> u16 {
        match self { Self::Twelve => 0xfff, Self::Sixteen => 0xffff }
    }
}

// One real BPB and address space per DOS FAT type. Store only sectors the
// fixture populates; any invalid device address fails instead of wrapping.
struct Image {
    width: Width,
    copies: u8,
    fat_sectors: u64,
    root: u64,
    data: u64,
    capacity: u64,
    sectors: BTreeMap<u64, Sector>,
    mutations: Vec<Option<u64>>,
}

impl Image {
    fn new(width: Width, copies: u8, root_entries: u16) -> Self {
        let (capacity, fat_sectors, label): (u16, u16, &[u8]) = match width {
            Width::Twelve => (2880, 9, b"FAT12   "),
            Width::Sixteen => (6000, 24, b"FAT16   "),
        };
        let root = 1 + u64::from(copies) * u64::from(fat_sectors);
        let data = root + u64::from(root_entries).div_ceil(16);
        let mut boot = [0; 512];
        boot[..3].copy_from_slice(&[0xeb, 0x3c, 0x90]);
        boot[3..11].copy_from_slice(b"MSDOS5.0");
        boot[11..13].copy_from_slice(&512u16.to_le_bytes());
        boot[13] = 1;
        boot[14] = 1;
        boot[16] = copies;
        boot[17..19].copy_from_slice(&root_entries.to_le_bytes());
        boot[19..21].copy_from_slice(&capacity.to_le_bytes());
        boot[21] = 0xf8;
        boot[22..24].copy_from_slice(&fat_sectors.to_le_bytes());
        boot[24..26].copy_from_slice(&18u16.to_le_bytes());
        boot[26..28].copy_from_slice(&2u16.to_le_bytes());
        boot[38] = 0x29;
        boot[54..62].copy_from_slice(label);
        boot[510..].copy_from_slice(&[0x55, 0xaa]);
        let mut disk = Self { width, copies, fat_sectors: u64::from(fat_sectors), root, data,
            capacity: u64::from(capacity), sectors: BTreeMap::new(), mutations: Vec::new() };
        disk.sectors.insert(0, boot);
        let eoc = width.end();
        for (cluster, value) in [(0, eoc & !7), (1, eoc), (2, eoc), (340, eoc), (341, 682),
                                 (682, 345), (345, eoc), (683, eoc)] {
            disk.link(cluster, value);
        }
        let mut root_table = [0; 512];
        entry(&mut root_table, b"DOCS       ", 0x10, 2, 0);
        entry(&mut root_table[32..], b"SIDEA   BIN", 0x20, 340, 512);
        entry(&mut root_table[64..], b"SIDEB   BIN", 0x20, 683, 512);
        entry(&mut root_table[96..], b"EMPTY   BIN", 0x20, 0, 0);
        disk.sectors.insert(root, root_table);
        let mut directory = [0; 512];
        entry(&mut directory, b"FILE    BIN", 0x20, 341, 1042);
        disk.sectors.insert(data, directory);
        for (cluster, byte) in [(340u64, 0x19), (341, 0x31), (682, 0x82), (345, 0x45), (683, 0x2a)] {
            disk.sectors.insert(data + cluster - 2, [byte; 512]);
        }
        disk
    }

    fn link(&mut self, cluster: u16, value: u16) {
        for copy in 0..self.copies { self.link_in(copy, cluster, value); }
    }

    fn link_in(&mut self, copy: u8, cluster: u16, value: u16) {
        let base = (1 + u64::from(copy) * self.fat_sectors) * 512;
        let index = u64::from(cluster);
        let (offset, bits, mask) = match self.width {
            Width::Sixteen => (2 * index, value, 0xffffu16),
            Width::Twelve if cluster % 2 == 0 => (3 * (index / 2), value, 0x0fff),
            Width::Twelve => (3 * (index / 2) + 1, value << 4, 0xfff0),
        };
        for (i, (&new, &keep)) in bits.to_le_bytes().iter().zip((!mask).to_le_bytes().iter()).enumerate() {
            let pos = base + offset + i as u64;
            let byte = &mut self.sectors.entry(pos / 512).or_insert([0; 512])[(pos % 512) as usize];
            *byte = (*byte & keep) | new;
        }
    }
}

impl Disk for &mut Image {
    fn sectors(&self) -> u64 { self.capacity }
    fn read(&mut self, lba: u64, out: &mut Sector) -> Result<(), i64> {
        assert!(lba < self.capacity);
        *out = self.sectors.get(&lba).copied().unwrap_or([0; 512]);
        Ok(())
    }
    fn write(&mut self, lba: u64, data: &Sector) -> Result<(), i64> {
        assert!(lba < self.capacity);
        self.sectors.insert(lba, *data);
        self.mutations.push(Some(lba));
        Ok(())
    }
    fn flush_supported(&mut self) -> Result<bool, i64> { Ok(true) }
    fn flush(&mut self) -> Result<(), i64> { self.mutations.push(None); Ok(()) }
}

#[test]
fn packed_links_cross_two_sector_boundaries_on_single_and_mirrored_fat12() {
    for copies in [1, 2] {
        let mut disk = Image::new(Width::Twelve, copies, 32);
        for copy in 0..copies {
            let first = 1 + u64::from(copy) * disk.fat_sectors;
            // Independent byte-level oracle for cluster pairs 340/341 and
            // 682/683. Both neighboring FAT entries are live files.
            assert_eq!(&disk.sectors[&first][510..], &[0xff, 0xaf]);
            assert_eq!(disk.sectors[&(first + 1)][0], 0x2a);
            assert_eq!(disk.sectors[&(first + 1)][511], 0x59);
            assert_eq!(&disk.sectors[&(first + 2)][..2], &[0xf1, 0xff]);
        }
        let mut media = Media::mount(&mut disk, Width::Twelve.format()).unwrap();
        let mut out = [0xc8; 32];
        assert_eq!(media.read_at(PATH, 500, &mut out), Ok((1042, 32)));
        assert_eq!(&out[..12], &[0x31; 12]);
        assert_eq!(&out[12..], &[0x82; 20]);
        assert_eq!(media.read_at(PATH, 1017, &mut out), Ok((1042, 25)));
        assert_eq!(&out[..7], &[0x82; 7]);
        assert_eq!(&out[7..25], &[0x45; 18]);
        assert_eq!(media.read_at(b"/media/EMPTY.BIN", 0, &mut out), Ok((0, 0)));
        assert_eq!(media.write_at(PATH, 0, b"x"), Err(-30));
        assert!(disk.mutations.is_empty());
    }
}

#[test]
fn fixed_root_never_exposes_padding_entries_in_a_nonfull_final_sector() {
    for width in [Width::Twelve, Width::Sixteen] {
        let mut disk = Image::new(width, 2, 17);
        let first = disk.sectors.get_mut(&disk.root).unwrap();
        for row in first.chunks_exact_mut(32) { row[0] = 0xe5; }
        let mut final_sector = [0; 512];
        entry(&mut final_sector, b"LAST    BIN", 0x20, 0, 0);
        entry(&mut final_sector[32..], b"GHOST   BIN", 0x20, 0, 0);
        disk.sectors.insert(disk.root + 1, final_sector);
        match Media::mount(&mut disk, width.format()) {
            Ok(mut media) => {
                let mut out = [0xdd];
                assert_eq!(media.read_at(b"/media/LAST.BIN", 0, &mut out), Ok((0, 0)));
                assert_eq!(media.read_at(b"/media/GHOST.BIN", 0, &mut out), Err(-2));
                assert_eq!(out, [0xdd]);
            }
            Err(e) => assert!(matches!(e, -74 | -95), "unexpected geometry error {e}"),
        }
        assert!(disk.mutations.is_empty());
    }
}

#[test]
fn declared_width_and_geometry_must_fit_the_device_and_table() {
    for width in [Width::Twelve, Width::Sixteen] {
        let other = match width { Width::Twelve => Width::Sixteen, Width::Sixteen => Width::Twelve };
        let mut disk = Image::new(width, 2, 32);
        assert!(Media::mount(&mut disk, other.format()).is_err());
        disk.capacity -= 1;
        assert!(Media::mount(&mut disk, width.format()).is_err());
        let mut short = Image::new(width, 2, 32);
        short.sectors.get_mut(&0).unwrap()[22..24].copy_from_slice(&1u16.to_le_bytes());
        assert!(Media::mount(&mut short, width.format()).is_err());
        assert!(disk.mutations.is_empty() && short.mutations.is_empty());
    }
}

#[test]
fn mirror_disagreement_and_fat16_clean_or_io_flags_are_rejected() {
    for width in [Width::Twelve, Width::Sixteen] {
        let mut disk = Image::new(width, 2, 32);
        disk.link_in(1, 341, 345);
        let mut media = Media::mount_writable(&mut disk, width.format()).unwrap();
        let mut out = [0xdc; 32];
        assert!(media.read_at(PATH, 0, &mut out).is_err());
        assert_eq!(out, [0xdc; 32]);
        assert!(media.write_at(PATH, 510, b"abc").is_err());
        assert!(disk.mutations.is_empty());
    }
    for cleared_flag in [0x8000, 0x4000] {
        let mut disk = Image::new(Width::Sixteen, 1, 32);
        let mut clean = Media::mount(&mut disk, Width::Sixteen.format()).unwrap();
        let mut out = [0];
        assert_eq!(clean.read_at(PATH, 512, &mut out), Ok((1042, 1)));
        assert_eq!(out, [0x82]);
        disk.link(1, 0xffff & !cleared_flag);
        assert!(Media::mount_writable(&mut disk, Width::Sixteen.format()).is_err());
        assert!(disk.mutations.is_empty());
    }
}

#[test]
fn invalid_free_reserved_bad_truncated_cyclic_or_outside_file_links_do_not_publish() {
    for (width, reserved, bad, outside) in [
        (Width::Twelve, 0xff0, 0xff7, 3500), (Width::Sixteen, 0xfff0, 0xfff7, 7000),
    ] {
        for link in [0, 1, reserved, bad, width.end(), 341, outside] {
            let mut disk = Image::new(width, 2, 32);
            disk.link(341, link);
            let mut media = Media::mount_writable(&mut disk, width.format()).unwrap();
            let mut out = [0xcf; 7];
            assert!(media.read_at(PATH, 0, &mut out).is_err());
            assert_eq!(out, [0xcf; 7]);
            assert!(media.write_at(PATH, 510, b"bad").is_err());
            assert!(disk.mutations.is_empty());
        }
    }
}

#[test]
fn bounded_overwrite_preserves_every_other_byte_and_refuses_protected_or_shared_data() {
    for width in [Width::Twelve, Width::Sixteen] {
        let mut disk = Image::new(width, 2, 32);
        let mut expected = disk.sectors.clone();
        let first = disk.data + 341 - 2;
        let second = disk.data + 682 - 2;
        expected.get_mut(&first).unwrap()[510..].copy_from_slice(b"ab");
        expected.get_mut(&second).unwrap()[..3].copy_from_slice(b"cde");
        let mut media = Media::mount_writable(&mut disk, width.format()).unwrap();
        assert_eq!(media.write_at(PATH, 510, b"abcde"), Ok(5));
        assert_eq!(disk.sectors, expected);
        assert_eq!(disk.mutations, [Some(first), Some(second), None]);
        let mut cold = Media::mount(&mut disk, width.format()).unwrap();
        let mut out = [0; 5];
        assert_eq!(cold.read_at(PATH, 510, &mut out), Ok((1042, 5)));
        assert_eq!(&out, b"abcde");
        disk.mutations.clear();
        disk.sectors.get_mut(&disk.data).unwrap()[11] |= 1;
        let mut writable = Media::mount_writable(&mut disk, width.format()).unwrap();
        assert_eq!(writable.write_at(PATH, 510, b"abcde"), Err(-13));
        assert!(disk.mutations.is_empty());
        disk.sectors.get_mut(&disk.data).unwrap()[11] &= !1;
        // This live root file shares the second cluster of the requested
        // two-sector overwrite. Reject the entire operation before writing.
        let root = disk.sectors.get_mut(&disk.root).unwrap();
        entry(&mut root[128..], b"SHARED  BIN", 0x20, 682, 530);
        let mut writable = Media::mount_writable(&mut disk, width.format()).unwrap();
        assert!(writable.write_at(PATH, 510, b"abcde").is_err());
        assert!(disk.mutations.is_empty());
    }
}
