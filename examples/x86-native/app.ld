ENTRY(_start)

PHDRS {
    text PT_LOAD FLAGS(5);
    data PT_LOAD FLAGS(6);
}

SECTIONS {
    . = 0x400000;
    .text : { *(.text .text.*) *(.rodata .rodata.*) } :text
    ASSERT(. <= 0x401000, "executable exceeds x86 user code page")
    . = 0x401000;
    .data : { *(.data .data.*) } :data
    .bss (NOLOAD) : { *(.bss .bss.*) *(COMMON) } :data
    ASSERT(. <= 0x401800, "app data overlaps argument and stack area")
    /DISCARD/ : { *(.comment .note.* .eh_frame .eh_frame_hdr) }
}
