// EL3 enters masked S-EL1 with x0..x7 holding the unmodified request.
.section .text.entry,"ax"
.global tee_entry
.type tee_entry, %function
tee_entry:
    msr daifset, #15
    msr spsel, #1
    mov x9, #0x0e020000
    mov sp, x9
    adr x9, tee_vectors
    msr vbar_el1, x9
    isb
    movz w9, #0x4a00
    movk w9, #0xc300, lsl #16
    cmp x0, x9
    b.ne tee_exception_park
    b tee_dispatch
.size tee_entry, . - tee_entry

.section .text.completion,"ax"
.global tee_return_smc, tee_complete_smc
.type tee_return_smc, %function
tee_return_smc:
tee_complete_smc:
    smc #0
    b tee_exception_park
.size tee_return_smc, . - tee_return_smc

.section .text.arch,"ax"
.type tee_dispatch, %function
tee_dispatch:
    bl tee_version
    mov x2, x1
    mov x1, x0
    mov x3, xzr
    mov x4, xzr
    movz w0, #0x4a01
    movk w0, #0xc300, lsl #16
    b tee_return_smc
.size tee_dispatch, . - tee_dispatch

.global tee_panic_park, tee_exception_park
.type tee_panic_park, %function
tee_panic_park:
    b tee_exception_park
.size tee_panic_park, . - tee_panic_park
.type tee_exception_park, %function
tee_exception_park:
    msr daifset, #15
    smc #1
1:  wfe
    b 1b
.size tee_exception_park, . - tee_exception_park

.section .tee_vectors,"ax"
.balign 2048
.global tee_vectors
tee_vectors:
.rept 16
    b tee_exception_park
    .space 124, 0
.endr
.size tee_vectors, . - tee_vectors
