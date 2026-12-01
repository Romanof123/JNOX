use core::arch::global_asm;

global_asm!(
    r#"
    .pushsection .text.jnox_tee_call,"ax",%progbits
    .balign 4
    .global jnox_tee_call
    .type jnox_tee_call,%function
jnox_tee_call:
    // Keep the local result pointer and link on the caller's stack.
    stp x2, x30, [sp, #-16]!
    mov x2, xzr
    mov x3, xzr
    mov x4, xzr
    mov x5, xzr
    mov x6, xzr
    mov x7, xzr
    .global jnox_tee_smc
jnox_tee_smc:
    smc #0
    .global jnox_tee_resume
jnox_tee_resume:
    ldp x8, x30, [sp], #16
    stp x0, x1, [x8]
    stp x2, x3, [x8, #16]
    ret
    .size jnox_tee_call, . - jnox_tee_call
    .popsection
"#,
    options(raw)
);

unsafe extern "C" {
    fn jnox_tee_call(function: u64, reserved: u64, reply: *mut u64);
}

pub(crate) fn call(function: u64, reserved: u64) -> [u64; 4] {
    let mut reply = [0; 4];
    // SAFETY: The dedicated virt boot profile enters at NS-EL1 on its aligned
    // kernel stack. Its monitor restores SP, callee-saved registers and SIMD.
    // The wrapper writes four u64s to this live array after the SMC returns.
    unsafe { jnox_tee_call(function, reserved, reply.as_mut_ptr()) };
    reply
}

#[cfg(any(feature = "tee-storage-bench", feature = "tee-media-bench"))]
global_asm!(
    r#"
    .pushsection .text.jnox_tee_storage_call,"ax",%progbits
    .balign 4
    .global jnox_tee_storage_call
    .type jnox_tee_storage_call,%function
jnox_tee_storage_call:
    stp x3, x30, [sp, #-16]!
    mov x3, xzr
    mov x4, xzr
    mov x5, xzr
    mov x6, xzr
    mov x7, xzr
    .global jnox_tee_storage_smc
jnox_tee_storage_smc:
    smc #0
    .global jnox_tee_storage_resume
jnox_tee_storage_resume:
    ldp x8, x30, [sp], #16
    stp x0, x1, [x8]
    stp x2, x3, [x8, #16]
    ret
    .size jnox_tee_storage_call, . - jnox_tee_storage_call
    .popsection
"#,
    options(raw)
);

#[cfg(any(feature = "tee-storage-bench", feature = "tee-media-bench"))]
pub(crate) fn storage_call(function: u64, ticket: u64, word: u64) -> [u64; 4] {
    unsafe extern "C" {
        fn jnox_tee_storage_call(function: u64, ticket: u64, word: u64, reply: *mut u64);
    }
    let mut reply = [0; 4];
    // The assembly saves the private array pointer on the NS kernel stack and
    // clears x3..x7 before SMC. Only the service ID and two scalar inputs cross.
    unsafe { jnox_tee_storage_call(function, ticket, word, reply.as_mut_ptr()); }
    reply
}
