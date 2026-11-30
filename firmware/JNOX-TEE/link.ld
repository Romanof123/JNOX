ENTRY(tee_entry)
PHDRS { flash PT_LOAD FLAGS(5); }
SECTIONS {
    . = 0x20000;
    .entry : { KEEP(*(.text.entry)) } :flash
    . = 0x20040;
    .completion : { KEEP(*(.text.completion)) } :flash
    .text : { *(.text .text.*) } :flash
    .rodata : { *(.rodata .rodata.*) } :flash
    . = 0x20800;
    .vectors : { KEEP(*(.tee_vectors)) } :flash
    .mutable (NOLOAD) : { *(.data .data.* .bss .bss.* .got .got.* COMMON) } :flash
    /DISCARD/ : { *(.eh_frame* .comment .note*) }
}
ASSERT(tee_entry == 0x20000, "incorrect payload entry")
ASSERT(tee_complete_smc == 0x20040, "incorrect completion PC")
ASSERT(tee_vectors == 0x20800 && SIZEOF(.vectors) == 2048, "invalid EL1 vector layout")
ASSERT(SIZEOF(.mutable) == 0, "unexpected writable payload data")
