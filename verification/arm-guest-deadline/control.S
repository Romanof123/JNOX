// Independently built register-only JNOX EL0 control job.
// x0 = job generation, x1 = counter ticks per ms. Return the sampled start
// and the number of high-alarm samples in a deterministic 256-sample ramp.
.text
.global _start
_start:
    isb
    mrs x4, cntpct_el0
#ifdef LATE
    cmp x0, #5
    b.ne run
    mov x2, #14
    madd x2, x2, x1, x4
delay:
    isb
    mrs x3, cntpct_el0
    cmp x3, x2
    b.lo delay
#endif
run:
    mov x1, #0
    mov x2, #256
    mov x5, #17
loop:
    sub x2, x2, #1
    madd x3, x2, x5, x0
    and x3, x3, #255
    cmp x3, #240
    cinc x1, x1, hs
    cbnz x2, loop
    // Include the job number to expose stale results.
    orr x1, x1, x0, lsl #8
    mov x0, x4
    svc #0x42
    brk #0
