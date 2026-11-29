extern crate std;
use super::*;
use std::vec::Vec;

#[derive(Clone)]
struct Disk {
    sectors: [Sector; 18],
    calls: Vec<Option<u64>>,
    fail_at: Option<usize>,
    bad_read: Option<u64>,
}

fn make_directory(names: &[&[u8]]) -> Sector {
    let mut sector = [0; SECTOR_BYTES];
    sector[..8].copy_from_slice(b"JNXSAFE2");
    sector[8] = names.len() as u8;
    for (i, name) in names.iter().enumerate() {
        let start = 16 + 32*i;
        sector[start] = name.len() as u8;
        sector[start+1..start+1+name.len()].copy_from_slice(name);
    }
    Record::seal(&mut sector);
    sector
}

impl Disk {
    fn sample() -> Self {
        let names: [&[u8]; 4] = [b"config", b"calibration", b"clock", b"last_slot"];
        let mut sectors = [[0x67; SECTOR_BYTES]; 18];
        sectors[0] = make_directory(&names);
        let directory = Directory::decode(&sectors[0], 18).unwrap();
        for name in names {
            let path = [b"/safe/".as_slice(), name].concat();
            let slot = directory.lookup(&path).unwrap();
            let base = slot.base() as usize;
            sectors[base+2].fill(0);
            sectors[base+2][..name.len()].copy_from_slice(name);
            let record = Record { generation: 1, length: name.len(), data_crc: crc32c(&sectors[base+2]) };
            slot.encode(&record, &mut sectors[base]);
            sectors[base+1] = sectors[base];
        }
        Self { sectors, calls: Vec::new(), fail_at: None, bad_read: None }
    }
    fn operation(&mut self, lba: Option<u64>) -> Result<(), i64> {
        self.calls.push(lba);
        if self.fail_at == Some(self.calls.len()) { Err(-110) } else { Ok(()) }
    }
}

impl Block for &mut Disk {
    fn capacity(&mut self) -> Result<u64, i64> { Ok(18) }
    fn flush_supported(&mut self) -> Result<bool, i64> { Ok(true) }
    fn read(&mut self, lba: u64, out: &mut Sector) -> Result<(), i64> {
        if self.bad_read == Some(lba) { return Err(-110); }
        *out = self.sectors[lba as usize];
        Ok(())
    }
    fn write(&mut self, lba: u64, data: &Sector) -> Result<(), i64> {
        self.sectors[lba as usize] = *data;
        self.operation(Some(lba))
    }
    fn flush(&mut self) -> Result<(), i64> { self.operation(None) }
}

#[test]
fn each_file_has_its_own_generation_and_slot_at_both_extent_limits() {
    let mut disk = Disk::sample();
    let before = disk.sectors;
    let mut out = [0; SECTOR_BYTES];
    let mut volume = Volume::mount(&mut disk).unwrap();
    assert_eq!(volume.replace(FILE_PATH, b"edited"), Ok(2));
    assert_eq!(volume.read(b"/safe/last_slot", &mut out), Ok((1,9)));
    assert_eq!(volume.block.sectors[5..], before[5..]);
    assert_eq!(volume.replace(b"/safe/last_slot", &[0x41; SECTOR_BYTES]), Ok(2));
    assert_eq!(volume.replace(b"/safe/last_slot", b""), Ok(3));
    assert_eq!(volume.read(FILE_PATH, &mut out), Ok((2,6)));
    assert_eq!(&out[..6], b"edited");
    assert_eq!(volume.read(b"/safe/last_slot", &mut out), Ok((3,0)));
    assert_eq!(out, [0; SECTOR_BYTES]);
    assert_eq!(disk.calls[..6], [Some(4),None,Some(1),None,Some(2),None]);
    assert_eq!(disk.sectors[5..13], before[5..13]);
    assert_eq!(disk.sectors[17], before[17]);
}

#[test]
fn every_mutation_error_latches_and_remount_selects_the_ordered_record() {
    for boundary in 1..=6 {
        let mut disk = Disk::sample();
        disk.fail_at = Some(boundary);
        let original = disk.sectors;
        let mut out = [0xf0; SECTOR_BYTES];
        let mut mounted = Volume::mount(&mut disk).unwrap();
        assert_eq!(mounted.replace(FILE_PATH,b"new"), Err(-110));
        assert_eq!(mounted.read(FILE_PATH,&mut out), Err(EIO));
        assert_eq!(out, [0xf0; SECTOR_BYTES]);
        let mut fresh = Volume::mount(&mut disk).unwrap();
        let (generation,expected): (u64,&[u8]) = if boundary < 3 { (1,b"config") } else { (2,b"new") };
        assert_eq!(fresh.read(FILE_PATH,&mut out), Ok((generation,expected.len())));
        assert_eq!(&out[..expected.len()], expected);
        if (3..=4).contains(&boundary) {
            assert_eq!(fresh.replace(FILE_PATH,b"x"),Err(-30));
        }
        assert_eq!(disk.calls.len(),boundary);
        assert_eq!(disk.sectors[5..], original[5..]);
    }
}

#[test]
fn torn_copy_survives_read_only_and_a_real_read_error_propagates() {
    for damaged in [1usize, 2] {
        let mut disk = Disk::sample();
        Volume::mount(&mut disk).unwrap().replace(FILE_PATH,b"new").unwrap();
        disk.calls.clear();
        disk.sectors[damaged][15] ^= 0x80;
        let mut fresh = Volume::mount(&mut disk).unwrap();
        let mut out = [0; SECTOR_BYTES];
        assert_eq!(fresh.read(FILE_PATH,&mut out),Ok((2,3)));
        assert_eq!(&out[..3],b"new");
        assert_eq!(fresh.replace(FILE_PATH,b"other"),Err(-30));
        assert!(fresh.block.calls.is_empty());
        assert_eq!(fresh.replace(b"/safe/calibration",b"neighbor"),Ok(2));
        fresh.block.bad_read = Some(damaged as u64);
        assert_eq!(fresh.read(FILE_PATH,&mut out),Err(-110));
    }
}

#[test]
fn detects_conflicting_swapped_or_missing_metadata_without_touching_neighbor() {
    let baseline = Disk::sample();
    let mut current = baseline.clone();
    Volume::mount(&mut current).unwrap().replace(FILE_PATH,b"new").unwrap();
    let mut newer = current.clone();
    Volume::mount(&mut newer).unwrap().replace(FILE_PATH,b"third").unwrap();
    let mut contradictory = current.sectors[1];
    contradictory[16] = 5;
    Record::seal(&mut contradictory);
    for (a,b) in [(baseline.sectors[1],current.sectors[2]),
                  (newer.sectors[1],baseline.sectors[2]),
                  (current.sectors[1],contradictory),
                  (baseline.sectors[5],baseline.sectors[6])] {
        let mut disk = current.clone();
        disk.sectors[1] = a;
        disk.sectors[2] = b;
        let mut out = [0xfc; SECTOR_BYTES];
        let mut mounted = Volume::mount(&mut disk).unwrap();
        assert_eq!(mounted.read(FILE_PATH,&mut out),Err(EBADMSG));
        assert_eq!(out, [0xfc; SECTOR_BYTES]);
        assert_eq!(mounted.read(b"/safe/calibration",&mut out),Ok((1,11)));
    }
    // A is strictly newer. Its selected payload is corrupt but B's older
    // payload remains intact. Returning B here would silently roll back.
    current.sectors[2] = baseline.sectors[2];
    current.sectors[4][0] ^= 0xff;
    let mut out = [0xfc; SECTOR_BYTES];
    assert_eq!(Volume::mount(&mut current).unwrap().read(FILE_PATH,&mut out),Err(EBADMSG));
    assert_eq!(out, [0xfc; SECTOR_BYTES]);
}

#[test]
fn directory_revalidation_rejects_duplicate_invalid_names_padding_and_short_media() {
    for names in [[b"dup".as_slice(), b"dup"], [b"." ,b"ok"], [b"ok",b"../out"], [b"",b"other"]] {
        assert!(matches!(Directory::decode(&make_directory(&names),18),Err(EBADMSG)));
    }
    let mut disk = Disk::sample();
    assert!(matches!(Directory::decode(&disk.sectors[0],16),Err(ENOSPC)));
    let mut changed = make_directory(&[b"first",b"calibration",b"clock",b"last_slot"]);
    let mut volume = Volume::mount(&mut disk).unwrap();
    volume.block.sectors[0] = changed;
    let mut out = [0xfe; SECTOR_BYTES];
    assert_eq!(volume.read(FILE_PATH,&mut out),Err(EBADMSG));
    assert_eq!(out,[0xfe; SECTOR_BYTES]);
    changed[200] = 1;
    Record::seal(&mut changed);
    assert!(matches!(Directory::decode(&changed,18),Err(EBADMSG)));
}
