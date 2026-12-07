unsafe extern "C" {
    static __bss_end: u8;
}

// Multiboot v1 structures reside in physical RAM supplied by the bootloader.
// Only the bootstrap map includes module storage above the kernel.
fn boot_bytes(base: usize, size: usize) -> &'static [u8] {
    const RAM_END: usize = 64 * 1024 * 1024;
    assert!((0x1000..RAM_END).contains(&base) && (1..=RAM_END - base).contains(&size));
    unsafe { core::slice::from_raw_parts(base as *const u8, size) }
}

fn word(bytes: &[u8], at: usize) -> usize {
    u32::from_le_bytes(bytes[at..at + 4].try_into().unwrap()) as usize
}

#[cfg(x86_supervision)]
pub(super) fn omission(info: usize) -> bool {
    let header = boot_bytes(info, 20);
    assert_ne!(word(header, 0) & (1 << 2), 0);
    let cmdline = word(header, 16);
    // QEMU prepends the boot filename. Accept exactly one explicit mode token.
    let mut len = 0;
    while len < 4096 && boot_bytes(cmdline + len, 1)[0] != 0 {
        len += 1;
    }
    assert!(len < 4096);
    let mut mode = None;
    for token in boot_bytes(cmdline, len).split(u8::is_ascii_whitespace) {
        if let Some(value) = token.strip_prefix(b"supervision=") {
            assert!(mode.is_none());
            mode = Some(match value {
                b"normal" => false,
                b"omit" => true,
                _ => panic!("invalid supervision mode"),
            });
        }
    }
    mode.expect("missing supervision mode")
}

pub(super) fn modules(info: usize) -> [&'static [u8]; 2] {
    let header = boot_bytes(info, 28);
    assert_ne!(word(header, 0) & (1 << 3), 0);
    assert_eq!(word(header, 20), 2);
    let records = boot_bytes(word(header, 24), 32);
    let mut previous_end = (&raw const __bss_end) as usize;
    [0, 16].map(|offset| {
        let start = word(records, offset);
        let end = word(records, offset + 4);
        assert!(start >= previous_end && end > start);
        previous_end = end;
        boot_bytes(start, end - start)
    })
}

