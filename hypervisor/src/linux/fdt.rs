//! Check the guest-visible memory and initrd contract in a dtc v17 FDT.
use crate::stage2::{IPA_START, RAM_BYTES};

fn u32_at(bytes: &[u8], at: usize) -> Option<u32> {
    Some(u32::from_be_bytes(bytes.get(at..at.checked_add(4)?)?.try_into().ok()?))
}

fn cstr(bytes: &[u8], at: usize) -> Option<&[u8]> {
    let remaining = bytes.get(at..)?;
    Some(&remaining[..remaining.iter().position(|&byte| byte == 0)?])
}

fn aligned(n: usize) -> usize { (n + 3) & !3 }

pub(super) fn matches_profile(bytes: &[u8], initrd: usize, size: usize) -> bool {
    validate(bytes, initrd as u64, (initrd + size) as u64) == Some(())
}

fn validate(bytes: &[u8], start: u64, end: u64) -> Option<()> {
    if u32_at(bytes, 0)? != 0xd00d_feed || u32_at(bytes, 4)? as usize != bytes.len()
        || u32_at(bytes, 20)? != 17 || u32_at(bytes, 24)? > 17 { return None; }
    let struct_at = u32_at(bytes, 8)? as usize;
    let strings_at = u32_at(bytes, 12)? as usize;
    let reserve_at = u32_at(bytes, 16)? as usize;
    let strings_len = u32_at(bytes, 32)? as usize;
    let struct_len = u32_at(bytes, 36)? as usize;
    // This profile has no reserved-memory entries; DTB, Image and initramfs
    // are supplied as distinct inputs. dtc places the strings after tokens.
    if reserve_at < 40 || reserve_at & 7 != 0 || struct_at & 3 != 0
        || reserve_at.checked_add(16)? > struct_at || bytes.get(reserve_at..reserve_at+16)? != [0; 16]
        || struct_at.checked_add(struct_len)? > strings_at { return None; }
    let tokens = bytes.get(struct_at..struct_at + struct_len)?;
    let strings = bytes.get(strings_at..strings_at.checked_add(strings_len)?)?;
    let mut cursor = 0;
    let mut depth = 0u32;
    let mut root_seen = false;
    let mut chosen_seen = false;
    let mut memory_seen = false;
    let mut child: &[u8] = b"";
    let mut fields = 0u8;
    while cursor < tokens.len() {
        let token = u32_at(tokens, cursor)?;
        cursor += 4;
        match token {
            1 => {
                let name = cstr(tokens, cursor)?;
                cursor = aligned(cursor + name.len() + 1);
                if depth == 0 {
                    if root_seen || !name.is_empty() { return None; }
                    root_seen = true;
                } else if depth == 1 {
                    child = name;
                    if child == b"chosen" {
                        if chosen_seen { return None; }
                        chosen_seen = true;
                    }
                    if child == b"memory" || child.starts_with(b"memory@") {
                        if memory_seen { return None; }
                        memory_seen = true;
                    }
                }
                depth += 1;
                if depth > 32 { return None; }
            }
            2 => { depth = depth.checked_sub(1)?; }
            3 => {
                if depth == 0 { return None; }
                let len = u32_at(tokens, cursor)? as usize;
                let name = cstr(strings, u32_at(tokens, cursor + 4)? as usize)?;
                cursor += 8;
                let value = tokens.get(cursor..cursor.checked_add(len)?)?;
                cursor = aligned(cursor + len);
                let checked = match (depth, name) {
                    (1, b"#address-cells") => Some((1, value == 2u32.to_be_bytes())),
                    (1, b"#size-cells") => Some((2, value == 2u32.to_be_bytes())),
                    (2, b"linux,initrd-start") if child == b"chosen" => Some((4, value == start.to_be_bytes())),
                    (2, b"linux,initrd-end") if child == b"chosen" => Some((8, value == end.to_be_bytes())),
                    (2, b"reg") if child == b"memory" || child.starts_with(b"memory@") => {
                        Some((16, value.len() == 16
                            && value[..8] == (IPA_START as u64).to_be_bytes()
                            && value[8..] == (RAM_BYTES as u64).to_be_bytes()))
                    }
                    (2, b"device_type") if value == b"memory\0" => {
                        Some((32, child == b"memory" || child.starts_with(b"memory@")))
                    }
                    _ => None,
                };
                if let Some((bit, valid)) = checked {
                    if !valid || fields & bit != 0 { return None; }
                    fields |= bit;
                }
            }
            4 => {}
            9 if depth == 0 && fields == 63 && cursor == tokens.len() => return Some(()),
            _ => return None,
        }
    }
    None
}
