//! The host accepts a statically linked little-endian AArch64 executable.
//! Check every load before changing guest RAM, including the BSS tails.
use core::ops::Range;
use crate::stage2::{IPA_START, RAM_BYTES, RAM_PA};

const MAX_SEGMENTS: usize = 16;

#[derive(Clone, Copy, Default)]
struct Segment {
    offset: usize,
    file_len: usize,
    ipa: usize,
    mem_len: usize,
    executable: bool,
}

pub struct Image<'a> {
    bytes: &'a [u8],
    segments: [Segment; MAX_SEGMENTS],
    used: usize,
    pub entry: usize,
}

fn word(bytes: &[u8], offset: usize) -> u64 {
    u64::from_le_bytes(bytes[offset..offset+8].try_into().unwrap())
}

fn intersects(a: Range<usize>, b: Range<usize>) -> bool {
    a.start < b.end && b.start < a.end
}

impl<'a> Image<'a> {
    pub fn parse(bytes: &'a [u8]) -> Option<Self> {
        if bytes.len() < 64 || &bytes[..7] != b"\x7fELF\x02\x01\x01"
            || bytes[16..20] != [2, 0, 183, 0] || bytes[20..24] != [1, 0, 0, 0]
            || bytes[52..56] != [64, 0, 56, 0] {
            return None;
        }
        let count = usize::from(u16::from_le_bytes([bytes[56], bytes[57]]));
        let headers = word(bytes, 32) as usize;
        let entry = word(bytes, 24) as usize;
        if !(1..=MAX_SEGMENTS).contains(&count) || headers < 64 || entry & 3 != 0 {
            return None;
        }
        let table = bytes.get(headers..headers.checked_add(count * 56)?)?;
        let mut image = Self { bytes, segments: [Segment::default(); MAX_SEGMENTS], used: 0, entry };
        let mut has_entry = false;
        for row in table.chunks_exact(56) {
            let kind = u32::from_le_bytes(row[..4].try_into().ok()?);
            if kind == 2 || kind == 3 { return None; } // PT_DYNAMIC or PT_INTERP
            if kind != 1 { continue; }
            let flags = u32::from_le_bytes(row[4..8].try_into().ok()?);
            let s = Segment { offset: word(row, 8) as usize, ipa: word(row, 24) as usize,
                file_len: word(row, 32) as usize, mem_len: word(row, 40) as usize,
                executable: flags & 1 != 0 };
            let align = word(row, 48) as usize;
            let end = s.ipa.checked_add(s.mem_len)?;
            if s.ipa != word(row, 16) as usize || s.file_len > s.mem_len
                || s.ipa < IPA_START || end > IPA_START + RAM_BYTES
                || s.offset.checked_add(s.file_len)? > bytes.len()
                || (align > 1 && (!align.is_power_of_two() || s.offset % align != s.ipa % align)) {
                return None;
            }
            if s.mem_len == 0 { continue; }
            if image.segments[..image.used].iter().any(|p|
                intersects(s.ipa..end, p.ipa..p.ipa + p.mem_len)) { return None; }
            if flags & 1 != 0 && entry >= s.ipa && entry.checked_add(4)? <= s.ipa + s.file_len {
                has_entry = true;
            }
            image.segments[image.used] = s;
            image.used += 1;
        }
        has_entry.then_some(image)
    }

    /// Caller owns the distinct, fixed guest RAM aperture and the CPU is in EL2.
    pub unsafe fn restore(&self) {
        unsafe { core::ptr::write_bytes(RAM_PA as *mut u8, 0, RAM_BYTES); }
        for s in &self.segments[..self.used] {
            // parse() bounds source and destination; firmware buffer is in host BSS.
            unsafe { core::ptr::copy_nonoverlapping(self.bytes.as_ptr().add(s.offset),
                (RAM_PA + (s.ipa - IPA_START)) as *mut u8, s.file_len); }
        }
    }

    pub fn executable_word(&self, ipa: usize) -> Option<u32> {
        let end = ipa.checked_add(4)?;
        let segment = self.segments[..self.used].iter().find(|s|
            s.executable && ipa >= s.ipa && end <= s.ipa + s.file_len)?;
        let offset = segment.offset + (ipa - segment.ipa);
        Some(u32::from_le_bytes(self.bytes[offset..offset + 4].try_into().ok()?))
    }
}
