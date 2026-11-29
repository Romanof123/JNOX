extern crate std;
use super::*;
use std::vec::Vec;

struct Memory {
    media: [[u8; 512]; 4],
    read_failure: Option<u64>,
    fail_mutation: Option<usize>,
    supports_flush: bool,
    reads: Vec<u64>,
    mutations: Vec<Option<u64>>,
}

impl Memory {
    fn new() -> Self {
        Self { media: [[0x71; 512], [0x15; 512], [0xcc; 512], [0x94; 512]],
               read_failure: None, fail_mutation: None, supports_flush: true,
               reads: Vec::new(), mutations: Vec::new() }
    }
    fn mutation(&mut self, op: Option<u64>) -> Result<(), i64> {
        self.mutations.push(op);
        if self.fail_mutation == Some(self.mutations.len()) { Err(-110) } else { Ok(()) }
    }
}

impl Disk for Memory {
    fn sectors(&self) -> u64 { self.media.len() as u64 }
    fn read(&mut self, lba: u64, sector: &mut [u8; 512]) -> Result<(), i64> {
        self.reads.push(lba);
        if self.read_failure == Some(lba) { return Err(-5); }
        *sector = self.media[lba as usize];
        Ok(())
    }
    fn flush_supported(&mut self) -> Result<bool, i64> { Ok(self.supports_flush) }
    fn write(&mut self, lba: u64, data: &[u8; 512]) -> Result<(), i64> {
        self.media[lba as usize] = *data;
        self.mutation(Some(lba))
    }
    fn flush(&mut self) -> Result<(), i64> { self.mutation(None) }
}

fn fragmented(_: &mut BoundedDisk<'_, Memory>, index: u64) -> Result<(u64, u64), i64> {
    match index { 0 => Ok((600, 3)), 1 => Ok((600, 1)), _ => Err(-27) }
}

#[test]
fn full_preflight_merges_across_non_adjacent_sectors_and_flushes_once() {
    let mut disk = Memory::new();
    let mut access = Access::Writable;
    let mut expected = disk.media;
    expected[3][509..].copy_from_slice(b"abc");
    expected[1][..4].copy_from_slice(b"defg");
    assert_eq!(overwrite(&mut disk, &mut access, 509, b"abcdefg", fragmented), Ok(7));
    assert_eq!(disk.media, expected);
    assert_eq!(disk.reads, [3, 1]);
    assert_eq!(disk.mutations, [Some(3), Some(1), None]);
    assert!(access == Access::Writable);
}

#[test]
fn second_mapping_or_read_failure_cannot_modify_first_sector() {
    for failure in 0..5 {
        let mut disk = Memory::new();
        if failure == 0 { disk.read_failure = Some(1); }
        let before = disk.media;
        let mut access = Access::Writable;
        let result = overwrite(&mut disk, &mut access, 511, &[1, 2], |d, index| {
            if index == 0 { return fragmented(d, 0); }
            match failure {
                1 => Err(-30),
                2 => Ok((600, 3)), // aliased logical sectors
                3 => Ok((599, 1)), // inconsistent length for the same file
                4 => Ok((600, 4)), // outside the physical device's capacity
                _ => fragmented(d, index),
            }
        });
        assert!(result.is_err());
        assert!(disk.mutations.is_empty());
        assert_eq!(disk.media, before);
        assert!(access == Access::Writable);
    }
}

#[test]
fn refused_sizes_and_missing_flush_never_submit_mutations() {
    let mut disk = Memory::new();
    let mut access = Access::Writable;
    for (offset, n, error) in [(0, 0, -22), (0, 513, -22), (599, 2, -27),
                               (600, 1, -27), (u64::MAX, 1, -27)] {
        assert_eq!(overwrite(&mut disk, &mut access, offset, &[0; 513][..n], fragmented),
                   Err(error));
    }
    disk.supports_flush = false;
    assert_eq!(overwrite(&mut disk, &mut access, 0, b"x", fragmented), Err(-95));
    assert!(disk.mutations.is_empty());
    assert!(access == Access::Writable);
}

#[test]
fn failed_first_write_second_write_or_flush_never_acknowledges_bytes() {
    for boundary in 1..=3 {
        let mut disk = Memory::new();
        let mut access = Access::Writable;
        disk.fail_mutation = Some(boundary);
        assert_eq!(overwrite(&mut disk, &mut access, 511, b"xy", fragmented), Err(-110));
        assert_eq!(disk.mutations.len(), boundary);
        assert!(access == Access::Uncertain);
        assert_eq!(disk.media[3][511], b'x'); // submission may have reached media
    }
}
