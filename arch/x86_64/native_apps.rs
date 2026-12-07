//! Serial Multiboot application launcher for the single-vCPU PC profile.
use super::{Frame, STACK_BYTES, digit, hex, initial_frame, regs, serial, stack_base};
use crate::{out, start_timer, user_arch as arch, x86_trap};
use core::arch::global_asm;

global_asm!(
    r#"
    .section .bss,"aw",@nobits
    .balign 8
native_manager_rsp: .skip 8
    .section .text,"ax"
    .globl native_launch
native_launch:
    push rbp
    push rbx
    push r12
    push r13
    push r14
    push r15
    push rsi
    mov [rip + native_manager_rsp], rsp
    jmp x86_enter
    .globl native_return
native_return:
    mov rsp, [rip + native_manager_rsp]
    pop rcx
    mov cr3, rcx
    mov rax, rdi
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbx
    pop rbp
    ret
"#
);

unsafe extern "C" {
    fn native_launch(frame: usize, supervisor_root: usize) -> usize;
    fn native_return(status: usize) -> !;
    static __bss_end: u8;
}

// Multiboot v1 structures reside in physical RAM supplied by the bootloader.
// Only the bootstrap map includes module storage above the kernel.
fn boot_bytes(base: usize, size: usize) -> &'static [u8] {
    const RAM_END: usize = 64 * 1024 * 1024;
    assert!((0x1000..RAM_END).contains(&base) && (1..=RAM_END - base).contains(&size));
    unsafe { core::slice::from_raw_parts(base as *const u8, size) }
}

fn word(bytes: &[u8], at: usize) -> usize {
    u32::from_le_bytes(bytes[at..at + 4].try_into().unwrap()) as usize
}

fn modules(info: usize) -> [&'static [u8]; 2] {
    let header = boot_bytes(info, 28);
    assert_ne!(word(header, 0) & (1 << 3), 0);
    assert_eq!(word(header, 20), 2);
    let records = boot_bytes(word(header, 24), 32);
    let mut previous_end = (&raw const __bss_end) as usize;
    [0, 16].map(|offset| {
        let start = word(records, offset);
        let end = word(records, offset + 4);
        assert!(start >= previous_end && end > start);
        previous_end = end;
        boot_bytes(start, end - start)
    })
}

pub(crate) fn run(info: usize) -> ! {
    serial(b"NATIVE APPS\n");
    let images = modules(info);
    let supervisor_root = arch::active_root();
    unsafe { arch::initialize() };
    start_timer();
    for round in 1..=2 {
        for (id, name) in [b"rust".as_slice(), b"c"].into_iter().enumerate() {
            let base = stack_base(id);
            let status = unsafe {
                let Ok((entry, argv)) = arch::load_app(id, images[id], name, round) else {
                    serial(b"REJECT ");
                    digit(id);
                    serial(b"\n");
                    continue;
                };
                let frame = initial_frame(base, entry as *const ()) as *mut Frame;
                (*frame).cs = arch::USER_CS;
                (*frame).ss = arch::USER_SS;
                (*frame).rsp = arch::USER_STACK_TOP - 8;
                (*frame).registers[regs::RDI] = 2;
                (*frame).registers[regs::RSI] = argv;
                arch::activate(id, base + STACK_BYTES);
                serial(b"LOAD ");
                digit(id);
                serial(b" ROUND ");
                hex(round as usize);
                serial(b" ENTRY ");
                hex(entry);
                serial(b" CR3 ");
                hex(arch::active_root());
                serial(b" DATA ");
                hex(arch::data_pa(id));
                serial(b"\n");
                native_launch(frame as usize, supervisor_root)
            };
            assert_eq!(arch::active_root(), supervisor_root);
            serial(b"WAIT ");
            digit(id);
            serial(b" CODE ");
            hex(status);
            serial(b"\n");
            unsafe {
                arch::release_app(id);
                core::ptr::write_bytes(base as *mut u8, 0, STACK_BYTES);
            }
            serial(b"FREE ");
            digit(id);
            serial(b"\n");
        }
    }
    serial(b"JNOX x86_64 READY\n");
    out(0xf4, 0x10);
    unsafe { x86_trap() }
}

#[unsafe(no_mangle)]
unsafe extern "C" fn x86_dispatch(frame: *mut Frame) -> usize {
    let root = arch::active_root();
    let id = (0..2).find(|&id| arch::root_pa(id) == root).unwrap();
    assert_eq!(arch::rsp0(), stack_base(id) + STACK_BYTES);
    assert_eq!(frame as usize + size_of::<Frame>(), arch::rsp0());
    let frame = unsafe { &mut *frame };
    assert_eq!((frame.cs, frame.ss), (arch::USER_CS, arch::USER_SS));
    if frame.reason >> 63 != 0 {
        unsafe { native_return(usize::MAX) };
    }
    assert_eq!(frame.reason, 3);
    if frame.registers[regs::RAX] == 0x100 {
        let status = frame.registers[regs::RDI];
        serial(b"EXIT ");
        digit(id);
        serial(b" CS ");
        hex(frame.cs);
        serial(b" CODE ");
        hex(status);
        serial(b"\n");
        unsafe { native_return(status) };
    }
    frame.registers[regs::RAX] = (-38isize) as usize;
    frame as *mut Frame as usize
}
