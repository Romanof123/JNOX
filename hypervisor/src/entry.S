.arch armv8-a+simd
.section .text.boot,"ax"
.balign 4
.global _start
_start:
    msr daifset, #15
    mrs x0, CurrentEL
    cmp x0, #8
    b.ne hv_halt
    mrs x0, mpidr_el1
    and x0, x0, #255
    cbnz x0, hv_halt
    msr spsel, #1
    ldr x0, =__host_stack_top
    mov sp, x0
    ldr x0, =__host_bss_start
    ldr x1, =__host_bss_end
1:  cmp x0, x1
    b.hs 2f
    stp xzr, xzr, [x0], #16
    b 1b
2:  ldr x0, =hv_vectors
    msr vbar_el2, x0
    mov x0, #0x33ff
    msr cptr_el2, x0
    isb
    bl hv_main
.global hv_halt
hv_halt:
    wfe
    b hv_halt

.macro slot handler
    .balign 128
    b \handler
.endm
.balign 2048
hv_vectors:
    .rept 8
    slot hv_host_fault
    .endr
    slot hv_lower_sync
    slot hv_lower_irq
    .rept 6
    slot hv_host_fault
    .endr
.balign 128

// x0 contains the validated EL1 entry. Keep only the AAPCS callee-save
// state on the EL2 stack. No host pointer is passed to the guest.
.global hv_enter_guest
hv_enter_guest:
    stp x19,x20,[sp,#-16]!
    stp x21,x22,[sp,#-16]!
    stp x23,x24,[sp,#-16]!
    stp x25,x26,[sp,#-16]!
    stp x27,x28,[sp,#-16]!
    stp x29,x30,[sp,#-16]!
    msr elr_el2, x0
    mov x0,#0x3c5
    msr spsr_el2,x0
    ldr x0,=0x30d00800
    msr sctlr_el1,x0
    msr vbar_el1,xzr
    msr tcr_el1,xzr
    msr ttbr0_el1,xzr
    msr ttbr1_el1,xzr
    msr mair_el1,xzr
    msr cpacr_el1,xzr
    msr contextidr_el1,xzr
    msr tpidr_el0,xzr
    msr tpidrro_el0,xzr
    msr tpidr_el1,xzr
    msr sp_el0,xzr
    msr sp_el1,xzr
    msr cntp_ctl_el0,xzr
    msr cntv_ctl_el0,xzr
    msr cntvoff_el2,xzr
    msr cntkctl_el1,xzr
    msr fpcr,xzr
    msr fpsr,xzr
    .irp i,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31
    movi v\i\().16b,#0
    .endr
    // The native ABI supplies zero. Linux supplies its validated DTB IPA.
    mov x0,x1
    .irp i,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30
    mov x\i,xzr
    .endr
    isb
.global hv_guest_eret
hv_guest_eret:
    eret

// Save all guest GPRs. EL2 Rust is compiled for the soft-float target;
// it does not use the guest's SIMD state.
.global hv_lower_sync
hv_lower_sync:
    sub sp,sp,#256
    str x30,[sp,#240]
    adr x30,hv_guest_exception
    b .Lsave_guest
.global hv_lower_irq
hv_lower_irq:
    sub sp,sp,#256
    str x30,[sp,#240]
    adr x30,hv_guest_irq
.Lsave_guest:
    stp x0,x1,[sp,#0]
    stp x2,x3,[sp,#16]
    stp x4,x5,[sp,#32]
    stp x6,x7,[sp,#48]
    stp x8,x9,[sp,#64]
    stp x10,x11,[sp,#80]
    stp x12,x13,[sp,#96]
    stp x14,x15,[sp,#112]
    stp x16,x17,[sp,#128]
    stp x18,x19,[sp,#144]
    stp x20,x21,[sp,#160]
    stp x22,x23,[sp,#176]
    stp x24,x25,[sp,#192]
    stp x26,x27,[sp,#208]
    stp x28,x29,[sp,#224]
    mov x0,sp
    blr x30
    cbnz x0,hv_return_to_host
    ldp x0,x1,[sp,#0]
    ldp x2,x3,[sp,#16]
    ldp x4,x5,[sp,#32]
    ldp x6,x7,[sp,#48]
    ldp x8,x9,[sp,#64]
    ldp x10,x11,[sp,#80]
    ldp x12,x13,[sp,#96]
    ldp x14,x15,[sp,#112]
    ldp x16,x17,[sp,#128]
    ldp x18,x19,[sp,#144]
    ldp x20,x21,[sp,#160]
    ldp x22,x23,[sp,#176]
    ldp x24,x25,[sp,#192]
    ldp x26,x27,[sp,#208]
    ldp x28,x29,[sp,#224]
    ldr x30,[sp,#240]
    add sp,sp,#256
    eret
.global hv_return_to_host
hv_return_to_host:
    add sp,sp,#256
    ldp x29,x30,[sp],#16
    ldp x27,x28,[sp],#16
    ldp x25,x26,[sp],#16
    ldp x23,x24,[sp],#16
    ldp x21,x22,[sp],#16
    ldp x19,x20,[sp],#16
    ret
