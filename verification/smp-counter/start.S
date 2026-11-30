.section .text.boot, "ax"
.balign 4
.global _start
.type _start, %function
_start:
    msr daifset, #15
    msr spsel, #1
    ldr x0, =__stack0_top
    mov sp, x0
    ldr x1, =__bss_start
    ldr x2, =__bss_end
1:  cmp x1, x2
    b.hs 2f
    str xzr, [x1], #8
    b 1b
2:  dsb sy
    mov x0, sp
    b primary
.size _start, . - _start

.global secondary_entry
.type secondary_entry, %function
secondary_entry:
    // PSCI passes the CPU_ON context ID in x0.
    msr daifset, #15
    msr spsel, #1
    ldr x1, =__stack1_top
    mov sp, x1
    mov x1, sp
    b secondary
.size secondary_entry, . - secondary_entry
