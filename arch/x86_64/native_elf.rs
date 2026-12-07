//! Static x86-64 ELF loading for one RX page and one private RW/NX data/stack page.

pub const CODE_BASE: usize = 0x400000;
pub const DATA_BASE: usize = CODE_BASE + 4096;
/// The upper half of the data page belongs to the launch arguments and stack.
pub const DATA_LIMIT: usize = 2048;

const HEADER_SIZE: usize = 64;
const PHDR_SIZE: usize = 56;
const MAX_HEADERS: usize = 16;

#[derive(Debug, PartialEq, Eq)]
pub enum Error {
    Header,
    ProgramTable,
    HeaderType,
    StackHeader,
    Segment,
    FileRange,
    Entry,
}

// Each caller has already bounded the entire fixed-size header.
fn u16_at(bytes: &[u8], pos: usize) -> u16 {
    u16::from_le_bytes(bytes[pos..pos + 2].try_into().unwrap())
}
fn u32_at(bytes: &[u8], pos: usize) -> u32 {
    u32::from_le_bytes(bytes[pos..pos + 4].try_into().unwrap())
}
fn u64_at(bytes: &[u8], pos: usize) -> u64 {
    u64::from_le_bytes(bytes[pos..pos + 8].try_into().unwrap())
}

/// Validate the complete image before changing either destination. On success,
/// clear both pages (including BSS, stack and stale bytes from an earlier run).
pub fn load(bytes: &[u8], code: &mut [u8; 4096], data: &mut [u8; 4096]) -> Result<usize, Error> {
    let h = bytes.get(..HEADER_SIZE).ok_or(Error::Header)?;
    if &h[..9] != b"\x7fELF\x02\x01\x01\x00\x00"
        || u16_at(h, 16) != 2
        || u16_at(h, 18) != 62
        || u32_at(h, 20) != 1
        || u32_at(h, 48) != 0
        || u16_at(h, 52) as usize != HEADER_SIZE
    {
        return Err(Error::Header);
    }
    let phoff = usize::try_from(u64_at(h, 32)).map_err(|_| Error::ProgramTable)?;
    let count = usize::from(u16_at(h, 56));
    if phoff < HEADER_SIZE
        || u16_at(h, 54) as usize != PHDR_SIZE
        || !(1..=MAX_HEADERS).contains(&count)
    {
        return Err(Error::ProgramTable);
    }
    let table = bytes
        .get(phoff..)
        .and_then(|tail| tail.get(..count * PHDR_SIZE))
        .ok_or(Error::ProgramTable)?;

    let mut text = None;
    let mut writable = None;
    let mut have_stack = false;
    for ph in table.chunks_exact(PHDR_SIZE) {
        let flags = u32_at(ph, 4);
        let file_size = u64_at(ph, 32);
        let mem_size = u64_at(ph, 40);
        match u32_at(ph, 0) {
            0 => continue, // PT_NULL
            0x6474e551 => {
                // PT_GNU_STACK
                if have_stack || flags & !6 != 0 || file_size != 0 || mem_size != 0 {
                    return Err(Error::StackHeader);
                }
                have_stack = true;
                continue;
            }
            1 => {} // PT_LOAD
            _ => return Err(Error::HeaderType),
        }
        let va = u64_at(ph, 16);
        let (segment, capacity) = if flags == 5 && va == CODE_BASE as u64 {
            (&mut text, code.len())
        } else if flags == 6 && va == DATA_BASE as u64 {
            (&mut writable, DATA_LIMIT)
        } else {
            return Err(Error::Segment);
        };
        if segment.is_some() || mem_size == 0 || mem_size > capacity as u64 || file_size > mem_size
        {
            return Err(Error::Segment);
        }
        let file_offset = u64_at(ph, 8);
        let align = u64_at(ph, 48);
        if align > 1 && (!align.is_power_of_two() || va % align != file_offset % align) {
            return Err(Error::Segment);
        }
        let start = usize::try_from(file_offset).map_err(|_| Error::FileRange)?;
        *segment = Some(
            bytes
                .get(start..)
                .and_then(|tail| tail.get(..file_size as usize))
                .ok_or(Error::FileRange)?,
        );
    }
    let text = text.ok_or(Error::Entry)?;
    let entry = usize::try_from(u64_at(h, 24)).map_err(|_| Error::Entry)?;
    if !(CODE_BASE..CODE_BASE + text.len()).contains(&entry) {
        return Err(Error::Entry);
    }
    code.fill(0);
    code[..text.len()].copy_from_slice(text);
    data.fill(0);
    if let Some(initial) = writable {
        data[..initial.len()].copy_from_slice(initial);
    }
    Ok(entry)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn word(image: &mut [u8], offset: usize, value: u64) {
        image[offset..offset + 8].copy_from_slice(&value.to_le_bytes());
    }

    fn fixture() -> Vec<u8> {
        let mut bytes = vec![0u8; 8194];
        bytes[..9].copy_from_slice(b"\x7fELF\x02\x01\x01\x00\x00");
        for (at, value) in [(16, 2u16), (18, 62), (52, 64), (54, 56), (56, 2)] {
            bytes[at..at + 2].copy_from_slice(&value.to_le_bytes());
        }
        bytes[20] = 1;
        word(&mut bytes, 24, CODE_BASE as u64 + 1);
        word(&mut bytes, 32, 64);
        for (ph, flags, start, base) in [(64, 5, 4096, CODE_BASE), (120, 6, 8192, DATA_BASE)] {
            bytes[ph] = 1;
            bytes[ph + 4] = flags;
            word(&mut bytes, ph + 8, start);
            word(&mut bytes, ph + 16, base as u64);
            word(&mut bytes, ph + 32, 2);
            word(&mut bytes, ph + 40, 8);
            word(&mut bytes, ph + 48, 4096);
        }
        bytes[4096..4098].copy_from_slice(&[0x90, 0xc3]);
        bytes[8192..8194].copy_from_slice(&[0x51, 0x42]);
        bytes
    }

    #[test]
    fn maps_file_bytes_and_clears_previous_owner() {
        let bytes = fixture();
        let (mut code, mut data) = ([0xff; 4096], [0x55; 4096]);
        assert_eq!(load(&bytes, &mut code, &mut data), Ok(CODE_BASE + 1));
        assert_eq!(&code[..2], &[0x90, 0xc3]);
        assert_eq!(&data[..2], &[0x51, 0x42]);
        assert!(code[2..].iter().chain(&data[2..]).all(|&b| b == 0));
    }

    #[test]
    fn rejects_invalid_layout_without_modifying_destination() {
        let (mut code, mut data) = ([0xdd; 4096], [0xbb; 4096]);
        for (offset, value) in [
            (24, CODE_BASE as u64 + 2), // entry in zero-filled RX tail
            (32, u64::MAX),             // program table outside file
            (120, 2),
            (120, 3),                     // PT_DYNAMIC, PT_INTERP
            (124, 7),                     // writable/executable
            (136, 0x100000),              // kernel VA
            (128, u64::MAX),              // file offset
            (152, 9),                     // file size exceeds memory size
            (160, DATA_LIMIT as u64 + 1), // enters argument/stack reservation
            (168, 3),                     // invalid alignment
        ] {
            let mut bad = fixture();
            word(&mut bad, offset, value);
            assert!(load(&bad, &mut code, &mut data).is_err(), "offset {offset}");
        }
        let mut duplicate = fixture();
        duplicate.copy_within(64..120, 120);
        assert_eq!(load(&duplicate, &mut code, &mut data), Err(Error::Segment));
        assert_eq!(code, [0xdd; 4096]);
        assert_eq!(data, [0xbb; 4096]);
    }
}
