ENTRY(_start)
MEMORY { ram (rwx) : ORIGIN = 0x40200000, LENGTH = 1M }
PHDRS { code PT_LOAD FLAGS(5); data PT_LOAD FLAGS(6); }
SECTIONS {
    .text : { KEEP(*(.text.boot)) *(.text .text.*) } >ram :code
    .rodata : { *(.rodata .rodata.*) } >ram :code
    .data : ALIGN(4096) { *(.data .data.*) } >ram :data
    .bss (NOLOAD) : ALIGN(64) {
        __bss_start = .; *(.bss .bss.* COMMON) . = ALIGN(8); __bss_end = .;
    } >ram :data
    .stacks (NOLOAD) : ALIGN(4096) {
        __stack0_bottom = .; . += 4096; __stack0_top = .;
        __stack1_bottom = .; . += 4096; __stack1_top = .;
    } >ram :data
    /DISCARD/ : { *(.eh_frame* .comment .note*) }
}
