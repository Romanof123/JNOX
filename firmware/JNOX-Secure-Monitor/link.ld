ENTRY(_start)
MEMORY {
    ROM (rx)  : ORIGIN = 0, LENGTH = 128K
    SRAM (rw) : ORIGIN = 0x0e000000, LENGTH = 64K
}
SECTIONS {
    .text : {
        KEEP(*(.text.reset))
        KEEP(*(.text.vectors))
        *(.text .text.*)
    } > ROM
    .rodata : { *(.rodata .rodata.*) } > ROM
    .data : { *(.data .data.* .got .got.*) } > SRAM
    .bss (NOLOAD) : { *(.bss .bss.* COMMON) } > SRAM
    __monitor_stack_top = ORIGIN(SRAM) + LENGTH(SRAM);
    ASSERT(_start == 0, "EL3 reset entry must be zero")
    ASSERT(SIZEOF(.data) == 0 && SIZEOF(.bss) == 0, "monitor state belongs on its private stack")
    /DISCARD/ : { *(.eh_frame*) *(.comment) }
}
