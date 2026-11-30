OUTPUT_ARCH(aarch64)
ENTRY(_start)
PHDRS {
    code PT_LOAD FLAGS(5);
    data PT_LOAD FLAGS(6);
}
SECTIONS {
    . = 0x40080000;
    .text : { KEEP(*(.text.boot)) *(.text .text.*) } :code
    .rodata : { *(.rodata .rodata.*) } :code
    . = ALIGN(0x1000);
    .data : { *(.data .data.*) } :data
    .bss (NOLOAD) : ALIGN(0x1000) {
        __host_bss_start = .;
        *(.bss .bss.* COMMON)
        . = ALIGN(16);
        __host_bss_end = .;
    } :data
    .stack (NOLOAD) : { . += 0x8000; __host_stack_top = .; } :data
    ASSERT(__host_stack_top <= 0x48000000, "host overlaps guest RAM")
    /DISCARD/ : { *(.eh_frame .eh_frame_hdr) }
}
