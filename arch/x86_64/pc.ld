ENTRY(_start)
SECTIONS {
    . = 1M;
    .multiboot : { KEEP(*(.multiboot)) }
    .text ALIGN(4096) : { *(.text.boot) *(.text .text.*) }
    .rodata ALIGN(4096) : { *(.rodata .rodata.*) }
    .data ALIGN(4096) : { *(.data .data.*) *(.got .got.*) }
    .bss ALIGN(4096) (NOLOAD) : {
        __bss_start = .;
        *(.bss .bss.*) *(COMMON)
        __bss_end = .;
    }
    ASSERT(. <= 2M, "kernel exceeds the bootstrap identity map")
    /DISCARD/ : { *(.eh_frame*) *(.comment) *(.note*) }
}
