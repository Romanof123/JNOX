// Static Linux PID 1. The busy loop never yields, sleeps, or makes a syscall.
.text
.global _start
_start:
    mov x0, #1
    adr x1, message
    mov x2, #9
    mov x8, #64
    svc #0
    cmp x0, #9
    b.ne fail
    mov x19, #0
#ifdef IDLE
    adr x0, duration
    mov x1, #0
    mov x8, #101
    svc #0
#else
.global busy
busy:
    add x19, x19, #1
    b busy
#endif
fail:
    brk #0
.balign 8
duration: .quad 15, 0
message: .ascii "LOAD-ON!\n"
