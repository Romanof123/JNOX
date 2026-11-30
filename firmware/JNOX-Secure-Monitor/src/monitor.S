// QEMU virt-6.2, one Cortex-A72, EL3 and both lower worlds in AArch64.
.equ SCR_SECURE, 0x430           // RW, RES1[5:4], SMC enabled
.equ SCR_NORMAL, 0x431
.equ EL1H_MASKED, 0x3c5
.equ TEE_ENTRY, 0x20000
.equ TEE_COMPLETION, 0x20040
.equ TEE_STACK_TOP, 0x0e020000
.equ NORMAL_ENTRY, 0x40200000
.equ NORMAL_STACK_TOP, 0x48000000

// The outer frame belongs to NS until its call returns. While it is live,
// only a completion from S may use the inner frame. Both are in EL3 SRAM.
.equ VECTORS, 256               // 32 q registers, 16 bytes each
.equ FP_CONTROL, 768            // FPCR, FPSR
.equ RESUME_STATE, 784          // ELR_EL3, SPSR_EL3
.equ EL1_STATE, 800
.equ FRAME_SIZE, 992

.macro gprs op
    .irp n,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30
        \op x\n, [sp, #(8 * \n)]
    .endr
.endm
.macro simd op
    .irp n,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31
        \op q\n, [sp, #(VECTORS + 16 * \n)]
    .endr
.endm
.macro clear_simd
    .irp n,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31
        fmov d\n, xzr           // a scalar FP write also zeros bits 127:64
    .endr
    msr fpcr, xzr
    msr fpsr, xzr
.endm
.macro clear_private_gprs
    .irp n,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30
        mov x\n, xzr
    .endr
.endm

// Only this list and SCTLR_EL1 below are switched. The pinned payload
// has no timer, PMU, debug, interrupt-controller or peripheral users.
.macro el1_slot action, reg, slot
    .ifc \action,save
        mrs x9, \reg
        str x9, [x14, #(8 * \slot)]
    .endif
    .ifc \action,clear
        msr \reg, xzr
    .endif
    .ifc \action,restore
        ldr x9, [x14, #(8 * \slot)]
        msr \reg, x9
    .endif
.endm
.macro el1_regs action
    el1_slot \action, sp_el0,       0
    el1_slot \action, sp_el1,       1
    el1_slot \action, elr_el1,      2
    el1_slot \action, spsr_el1,     3
    el1_slot \action, vbar_el1,     4
    el1_slot \action, cpacr_el1,    5
    el1_slot \action, ttbr0_el1,    6
    el1_slot \action, ttbr1_el1,    7
    el1_slot \action, tcr_el1,      8
    el1_slot \action, mair_el1,     9
    el1_slot \action, amair_el1,   10
    el1_slot \action, esr_el1,     11
    el1_slot \action, far_el1,     12
    el1_slot \action, tpidr_el0,   13
    el1_slot \action, tpidrro_el0, 14
    el1_slot \action, tpidr_el1,   15
    el1_slot \action, contextidr_el1, 16
    el1_slot \action, afsr0_el1,   17
    el1_slot \action, afsr1_el1,   18
    el1_slot \action, par_el1,     19
    el1_slot \action, cntkctl_el1, 20
    el1_slot \action, csselr_el1,  21
.endm
.equ SCTLR_SLOT, 22

.section .text.reset, "ax"
.global _start
.type _start, %function
_start:
    msr daifset, #15
    mrs x9, CurrentEL
    cmp x9, #12
    b.ne monitor_fault
    msr spsel, #1
    ldr x9, =__monitor_stack_top
    mov sp, x9
    adr x9, monitor_vectors
    msr vbar_el3, x9
    msr cptr_el3, xzr
    isb
    // Catch absent/misplaced payloads before transferring control. The
    // bench verifies full ELF segments and digests before starting QEMU.
    mov x10, #TEE_ENTRY
    ldr w9, [x10]
    cbz w9, monitor_bad_handoff
    cmn w9, #1
    b.eq monitor_bad_handoff
    ldr w9, [x10, #(TEE_COMPLETION - TEE_ENTRY)]
    ldr w11, =0xd4000003       // smc #0
    cmp w9, w11
    b.ne monitor_bad_handoff
    ldr x10, =NORMAL_ENTRY
    ldr w9, [x10]
    cbz w9, monitor_bad_handoff
    cmn w9, #1
    b.eq monitor_bad_handoff

    // GICv2 Security Extensions: hand the NS physical timer PPI to
    // Group 1 and allow NS control of the priority mask.
    mov x10, #0x08000000
    ldr w9, [x10, #0x80]
    orr w9, w9, #(1 << 30)
    str w9, [x10, #0x80]
    mov x10, #0x08010000
    mov w9, #255
    str w9, [x10, #4]
    dsb sy

    mov x9, #SCR_NORMAL
    msr scr_el3, x9
    isb
    ldr x9, =0x30d00800       // Cortex-A72 SCTLR_EL1 RES1, M=C=I=0
    msr sctlr_el1, x9
    el1_regs clear
    mov x9, #NORMAL_STACK_TOP
    msr sp_el1, x9
    ldr x9, =NORMAL_ENTRY
    msr elr_el3, x9
    mov x9, #EL1H_MASKED
    msr spsr_el3, x9
    clear_simd
    .irp n,0,1,2,3,4,5,6,7
        mov x\n, xzr
    .endr
    clear_private_gprs
    isb
.global monitor_enter_normal
monitor_enter_normal:
    eret

.global monitor_bad_handoff
monitor_bad_handoff:
    b monitor_fault

// Lower-EL AArch64 synchronous exceptions alone enter the dispatcher.
// The other 15 vector slots park at EL3 with masked exceptions.
.section .text.vectors, "ax"
.balign 2048
.global monitor_vectors
monitor_vectors:
    .rept 8
        b monitor_fault
        .balign 128
    .endr
    b monitor_smc_entry
    .balign 128
    .rept 7
        b monitor_fault
        .balign 128
    .endr

// Landing used in S-EL1 before the payload installs its own vector table.
.balign 2048
monitor_secure_vectors:
    .rept 16
        b monitor_secure_fault
        .balign 128
    .endr
monitor_secure_fault:
    smc #1
    b monitor_secure_fault

.section .text.monitor, "ax"
.global monitor_smc_entry
.type monitor_smc_entry, %function
monitor_smc_entry:
    sub sp, sp, #FRAME_SIZE
    gprs str
    simd str
    mrs x9, fpcr
    mrs x10, fpsr
    add x14, sp, #FP_CONTROL
    stp x9, x10, [x14]
    mrs x9, elr_el3
    mrs x10, spsr_el3
    stp x9, x10, [x14, #16]
    and x10, x10, #0x1f
    cmp x10, #5               // AArch64 EL1h only
    b.ne monitor_fault
    mrs x9, esr_el3
    mov w10, #0x5e000000      // EC=SMC64, 32-bit instruction, imm16=0
    cmp w9, w10
    b.ne monitor_fault
    mrs x9, scr_el3
    tbz x9, #0, .Lfrom_secure

    ldr x9, =__monitor_stack_top - FRAME_SIZE
    cmp sp, x9
    b.ne monitor_fault
    bl monitor_accepts_request
    cbz w0, .Lunsupported
    add x14, sp, #EL1_STATE
    el1_regs save
    el1_slot save, sctlr_el1, SCTLR_SLOT

    dsb sy
    mov x9, #SCR_SECURE
    msr scr_el3, x9
    isb
    ldr x9, =0x30d00800
    msr sctlr_el1, x9
    isb
    el1_regs clear
    mov x9, #TEE_STACK_TOP
    msr sp_el1, x9
    adr x9, monitor_secure_vectors
    msr vbar_el1, x9
    mov x9, #(3 << 20)
    msr cpacr_el1, x9
    mov x9, #TEE_ENTRY
    msr elr_el3, x9
    mov x9, #EL1H_MASKED
    msr spsr_el3, x9
    clear_simd
    ldp x0, x1, [sp]
    ldp x2, x3, [sp, #16]
    ldp x4, x5, [sp, #32]
    ldp x6, x7, [sp, #48]
    clear_private_gprs
    clrex
    isb
.global monitor_enter_secure
monitor_enter_secure:
    eret

.Lfrom_secure:
    ldr x9, =__monitor_stack_top - 2 * FRAME_SIZE
    cmp sp, x9
    b.ne monitor_fault
    mrs x9, elr_el3
    ldr x10, =TEE_COMPLETION + 4
    cmp x9, x10
    b.ne monitor_fault
    add x0, sp, #FRAME_SIZE   // original NS x0..x7
    mov x1, sp                // S x0..x4
    bl monitor_accepts_completion
    cbz w0, monitor_fault
    ldp x0, x1, [sp, #8]
    ldp x2, x3, [sp, #24]
    add sp, sp, #FRAME_SIZE
    stp x0, x1, [sp]
    stp x2, x3, [sp, #16]

    dsb sy
    mov x9, #SCR_NORMAL
    msr scr_el3, x9
    isb
    add x14, sp, #EL1_STATE
    el1_regs restore
    el1_slot restore, sctlr_el1, SCTLR_SLOT
    isb
    b .Lresume

.Lunsupported:
    mov x9, #-1
    stp x9, xzr, [sp]
    stp xzr, xzr, [sp, #16]
.Lresume:
    add x14, sp, #RESUME_STATE
    ldp x9, x10, [x14]
    msr elr_el3, x9
    msr spsr_el3, x10
    add x14, sp, #FP_CONTROL
    ldp x9, x10, [x14]
    msr fpcr, x9
    msr fpsr, x10
    simd ldr
    gprs ldr
    add sp, sp, #FRAME_SIZE
    clrex
    isb
.global monitor_return_normal
monitor_return_normal:
    eret

.global monitor_fault
.type monitor_fault, %function
monitor_fault:
    msr daifset, #15
1:  wfe
    b 1b
