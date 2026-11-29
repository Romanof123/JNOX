//! Host-side validation shared by the shell packager and namespace broker build.
pub fn basename(name: &str) -> bool {
    (1..=31).contains(&name.len()) && !matches!(name, "." | "..")
        && name.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'-'))
}

pub fn entries(bytes: &[u8]) -> Vec<(&str, usize, usize)> {
    assert!(bytes.len() == 8192 && &bytes[..8] == b"JNOXROM1", "invalid ROM header");
    let word = |at| u32::from_le_bytes(bytes[at..at+4].try_into().unwrap()) as usize;
    let count = word(8);
    assert!(count <= 8 && bytes[12..16] == [0; 4], "invalid ROM file count or reserved bits");
    let mut records = Vec::with_capacity(count);
    let mut offset = 400;
    let mut previous = "";
    for i in 0..count {
        let at = 16 + 48*i;
        let field = &bytes[at..at+32];
        let end = field.iter().position(|&b| b == 0).expect("unterminated ROM name");
        let name = std::str::from_utf8(&field[..end]).expect("invalid ROM name");
        assert!(basename(name) && previous < name && field[end..].iter().all(|&b| b == 0),
            "invalid, duplicate or unsorted ROM filename");
        previous = name;
        let length = word(at+36);
        assert!(word(at+32) == offset && length <= bytes.len()-offset && bytes[at+40..at+48] == [0; 8],
            "invalid ROM file extent or reserved bits");
        records.push((name, offset, length));
        offset += length;
    }
    assert!(bytes[16+48*count..400].iter().chain(&bytes[offset..]).all(|&b| b == 0),
        "nonzero unused ROM bytes");
    records
}
