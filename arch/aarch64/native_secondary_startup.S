.section .bss.native_secondary_stack, "aw", %nobits
.balign 4096
.global jnox_native_secondary_stack_bottom, jnox_native_secondary_stack_top
jnox_native_secondary_stack_bottom:
    .skip {stack_bytes}
jnox_native_secondary_stack_top:

.section .text.native_secondary, "ax"
.balign 4
.global jnox_native_secondary_entry
.type jnox_native_secondary_entry, %function
jnox_native_secondary_entry:
    msr daifset, #15
    mrs x1, CurrentEL
    cmp x1, #4
    b.ne jnox_native_secondary_park
    // Match the boot CPU's untranslated, uncached handoff before touching RAM.
    mrs x1, sctlr_el1
    tbnz x1, #0, jnox_native_secondary_park
    tbnz x1, #2, jnox_native_secondary_park
    msr spsel, #1
    adrp x1, jnox_native_secondary_stack_top
    add x1, x1, :lo12:jnox_native_secondary_stack_top
    mov sp, x1
    mrs x2, cpacr_el1
    orr x2, x2, #(3 << 20)
    msr cpacr_el1, x2
    isb
    b {report}
.size jnox_native_secondary_entry, . - jnox_native_secondary_entry

.global jnox_native_secondary_publish
.type jnox_native_secondary_publish, %function
jnox_native_secondary_publish:
    adrp x1, {ack}
    add x1, x1, :lo12:{ack}
    stlr x0, [x1]
    dsb sy
    sev
.if {cross_core}
    b jnox_native_cross_secondary
.endif
.global jnox_native_secondary_park
jnox_native_secondary_park:
    wfe
    b jnox_native_secondary_park
.size jnox_native_secondary_publish, . - jnox_native_secondary_publish
