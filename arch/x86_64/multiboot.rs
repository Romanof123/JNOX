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
pub(super) fn mode(info: usize) -> u8 {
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
                b"normal" => 1,
                b"omit" => 2,
                b"spin" => 3,
                b"block" => 4,
                _ => panic!("invalid supervision mode"),
            });
        }
    }
    mode.expect("missing supervision mode")
}

fn boot_modules(info: usize, allow_policy: bool) -> ([&'static [u8]; 2], Option<&'static [u8]>) {
    let header = boot_bytes(info, 28);
    assert_ne!(word(header, 0) & (1 << 3), 0);
    let count = word(header, 20);
    assert!(count == 2 || (allow_policy && count == 3));
    let records = boot_bytes(word(header, 24), 16 * count);
    let mut previous_end = (&raw const __bss_end) as usize;
    let mut module = |offset| {
        let start = word(records, offset);
        let end = word(records, offset + 4);
        assert!(start >= previous_end && end > start);
        previous_end = end;
        boot_bytes(start, end - start)
    };
    let apps = [0, 16].map(&mut module);
    (apps, (count == 3).then(|| module(32)))
}

#[cfg(not(x86_supervision))]
pub(super) fn modules(info: usize) -> [&'static [u8]; 2] {
    boot_modules(info, false).0
}

#[cfg(x86_supervision)]
pub(super) fn workload(info: usize) -> ([&'static [u8]; 2], Option<&'static [u8]>) {
    boot_modules(info, true)
}
