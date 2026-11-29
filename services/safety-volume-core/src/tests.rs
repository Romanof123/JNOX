use super::*;
use std::{vec, vec::Vec};
extern crate std;

// Sector 3 and every inactive byte start nonzero to expose accidental clears.
struct Disk {
    sectors: [Sector; 4],
    capacity: u64,
    flush: bool,
    mutations: Vec<Option<u64>>,
    checkpoints: Vec<[Sector; 4]>,
    fail_at: Option<usize>,
    read_failure: Option<u64>,
}

impl Disk {
    fn with_file(generation: u64, bytes: &[u8]) -> Self {
        let mut sectors = [[0x65; SECTOR_BYTES]; 4];
        let bank = ((generation - 1) % 2) as usize;
        sectors[bank + 1].fill(0);
        sectors[bank + 1][..bytes.len()].copy_from_slice(bytes);
        let initial = Record { generation, length: bytes.len(), data_crc: crc32c(&sectors[bank + 1]) };
        initial.encode(&mut sectors[0]);
        Self { sectors, capacity: 4, flush: true, mutations: Vec::new(),
            checkpoints: Vec::new(), fail_at: None, read_failure: None }
    }

    // Snapshot after each operation, including a write that reached storage
    // before its failure was observed by the caller.
    fn mutation(&mut self, lba: Option<u64>) -> Result<(), i64> {
        self.mutations.push(lba);
        self.checkpoints.push(self.sectors);
        if self.fail_at == Some(self.mutations.len()) { Err(-110) } else { Ok(()) }
    }
}

impl Block for &mut Disk {
    fn capacity(&mut self) -> Result<u64, i64> { Ok(self.capacity) }
    fn flush_supported(&mut self) -> Result<bool, i64> { Ok(self.flush) }
    fn read(&mut self, lba: u64, out: &mut Sector) -> Result<(), i64> {
        if self.read_failure == Some(lba) { return Err(-110); }
        *out = self.sectors[lba as usize];
        Ok(())
    }
    fn write(&mut self, lba: u64, data: &Sector) -> Result<(), i64> {
        self.sectors[lba as usize] = *data;
        self.mutation(Some(lba))
    }
    fn flush(&mut self) -> Result<(), i64> { self.mutation(None) }
}

fn reseal(header: &mut Sector) {
    let crc = crc32c(&header[..508]);
    header[508..].copy_from_slice(&crc.to_le_bytes());
}

#[test]
fn castagnoli_known_vector() {
    assert_eq!(crc32c(b"123456789"), 0xe3069283);
}

#[test]
fn reads_at_each_publication_boundary_and_preserves_other_sectors() {
    let mut disk = Disk::with_file(1, b"old");
    let old = disk.sectors;
    let new = [0xa7; SECTOR_BYTES];
    assert_eq!(Volume::mount(&mut disk).unwrap().replace(FILE_PATH, &new), Ok(2));
    assert_eq!(disk.mutations, vec![Some(2), None, Some(0), None]);
    let snapshots = disk.checkpoints.clone();
    for (i, state) in snapshots.into_iter().enumerate() {
        assert_eq!(state[1], old[1]);
        assert_eq!(state[3], old[3]);
        disk.sectors = state;
        let mut out = [0xfd; SECTOR_BYTES];
        let observation = Volume::mount(&mut disk).unwrap().read(FILE_PATH, &mut out);
        if i < 2 {
            assert_eq!(observation, Ok((1, 3)));
            assert_eq!(out, old[1]);
        } else {
            assert_eq!(observation, Ok((2, SECTOR_BYTES)));
            assert_eq!(out, new);
        }
    }
    let mut next = Volume::mount(&mut disk).unwrap();
    assert_eq!(next.replace(FILE_PATH, b""), Ok(3));
    let mut out = [0xee; SECTOR_BYTES];
    assert_eq!(next.read(FILE_PATH, &mut out), Ok((3, 0)));
    assert_eq!(out, [0; SECTOR_BYTES]);
    assert_eq!(disk.mutations[4..], [Some(1), None, Some(0), None]);
}

#[test]
fn an_uncertain_mutation_returns_its_error_and_closes_the_handle() {
    for fail_at in 1..=4 {
        let mut disk = Disk::with_file(1, b"old");
        disk.fail_at = Some(fail_at);
        let mut volume = Volume::mount(&mut disk).unwrap();
        assert_eq!(volume.replace(FILE_PATH, b"new"), Err(-110));
        let mut out = [0xcd; SECTOR_BYTES];
        assert_eq!(volume.read(FILE_PATH, &mut out), Err(EIO));
        assert_eq!(volume.replace(FILE_PATH, b"retry"), Err(EIO));
        assert_eq!(out, [0xcd; SECTOR_BYTES]);
        assert_eq!(disk.mutations.len(), fail_at);
        let (gen, data): (u64, &[u8]) = if fail_at < 3 { (1, b"old") } else { (2, b"new") };
        let mut fresh = Volume::mount(&mut disk).unwrap();
        assert_eq!(fresh.read(FILE_PATH, &mut out), Ok((gen, 3)));
        assert_eq!(&out[..3], data);
    }
}

#[test]
fn rejects_noncanonical_records_even_with_matching_checksums() {
    for (index, value) in [(0, 0), (8, 0), (17, 3), (20, 1), (21, 1), (300, 1)] {
        let mut disk = Disk::with_file(1, b"ok");
        disk.sectors[0][index] = value;
        reseal(&mut disk.sectors[0]);
        assert!(matches!(Volume::mount(&mut disk), Err(EBADMSG)));
        assert!(disk.mutations.is_empty());
    }
    let mut disk = Disk::with_file(1, b"ok");
    disk.sectors[1][150] = 1;
    let data_crc = crc32c(&disk.sectors[1]).to_le_bytes();
    disk.sectors[0][24..28].copy_from_slice(&data_crc);
    reseal(&mut disk.sectors[0]);
    assert!(matches!(Volume::mount(&mut disk), Err(EBADMSG)));
    disk.sectors[0].fill(0);
    assert!(matches!(Volume::mount(&mut disk), Err(EBADMSG)));
    assert!(disk.mutations.is_empty());
}

#[test]
fn revalidates_live_content_and_exposes_no_bytes_on_failure() {
    for bad_sector in [0, 1] {
        let mut disk = Disk::with_file(1, b"first");
        let mut volume = Volume::mount(&mut disk).unwrap();
        volume.block.sectors[bad_sector][0] ^= 1;
        let saved = volume.block.sectors;
        let mut out = [0xd5; SECTOR_BYTES];
        assert_eq!(volume.read(FILE_PATH, &mut out), Err(EBADMSG));
        assert_eq!(out, [0xd5; SECTOR_BYTES]);
        assert_eq!(volume.replace(FILE_PATH, b"second"), Err(EBADMSG));
        assert_eq!(disk.sectors, saved);
        assert!(disk.mutations.is_empty());
    }
}

#[test]
fn handles_limits_errors_and_refuses_unsupported_flush_before_writing() {
    let mut disk = Disk::with_file(1, b"A");
    disk.capacity = 2;
    assert!(matches!(Volume::mount(&mut disk), Err(ENOSPC)));
    disk.capacity = 3;
    disk.flush = false;
    let mut volume = Volume::mount(&mut disk).unwrap();
    let mut out = [0xff; SECTOR_BYTES];
    assert_eq!(volume.read(b"/safe/../config", &mut out), Err(ENOENT));
    assert_eq!(volume.replace(b"/other", b"B"), Err(ENOENT));
    assert_eq!(volume.replace(FILE_PATH, &[0; SECTOR_BYTES + 1]), Err(EFBIG));
    assert_eq!(volume.replace(FILE_PATH, b"B"), Err(EOPNOTSUPP));
    volume.block.read_failure = Some(1);
    assert_eq!(volume.read(FILE_PATH, &mut out), Err(-110));
    assert_eq!(volume.replace(FILE_PATH, b"B"), Err(-110));
    assert_eq!(out, [0xff; SECTOR_BYTES]);
    assert!(disk.mutations.is_empty());
    let mut disk = Disk::with_file(u64::MAX, b"final generation");
    let mut volume = Volume::mount(&mut disk).unwrap();
    assert_eq!(volume.read(FILE_PATH, &mut out), Ok((u64::MAX, 16)));
    assert_eq!(volume.replace(FILE_PATH, b"B"), Err(EOVERFLOW));
    assert!(disk.mutations.is_empty());
}
