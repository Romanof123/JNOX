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
}

pub(crate) fn run(info: usize) -> ! {
    serial(b"NATIVE APPS\n");
    let images = super::multiboot::modules(info);
    let supervisor_root = arch::active_root();
    unsafe { arch::initialize() };
    start_timer();
    #[cfg(x86_gpu_probe)]
    gpu_probe::initialize();
    let rounds = if cfg!(x86_gpu_probe) { 1 } else { 2 };
    for round in 1..=rounds {
        for (id, name) in [b"rust".as_slice(), b"c"].into_iter().enumerate() {
            let base = stack_base(id);
            let status = unsafe {
                let Ok((entry, argv)) = arch::load_app(id, images[id], name, round) else {
                    serial(b"REJECT ");
                    digit(id);
                    serial(b"\n");
                    #[cfg(x86_gpu_probe)]
                    panic!("invalid GPU probe executable");
                    #[cfg(not(x86_gpu_probe))]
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
            #[cfg(x86_gpu_probe)]
            assert_eq!(status, 0, "GPU probe application failed");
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
    #[cfg(x86_gpu_probe)]
    {
        frame.registers[regs::RAX] =
            gpu_probe::io(id, frame.registers[regs::RAX], frame.registers[regs::RDI]) as usize;
    }
    #[cfg(not(x86_gpu_probe))]
    {
        frame.registers[regs::RAX] = (-38isize) as usize;
    }
    frame as *mut Frame as usize
}


#[cfg(x86_gpu_probe)]
mod gpu_probe {
    use crate::{input, out};
    use core::arch::asm;

    const BRIDGE: u16 = 0x2f8;
    const TRACE: u16 = 0x3f8;
    const WIDTH: u16 = 768;
    const HEIGHT: u16 = 432;

    fn vbe(index: u16, value: u16) {
        unsafe {
            asm!("out dx, ax", in("dx") 0x1ceu16, in("ax") index, options(nostack, preserves_flags));
            asm!("out dx, ax", in("dx") 0x1cfu16, in("ax") value, options(nostack, preserves_flags));
        }
    }

    // QEMU Standard VGA exposes a banked 64 KiB window under the supervisor's
    // identity mapping. Keep its registers and memory inaccessible from CPL3.
    fn scanout(rgb: usize) -> isize {
        // One non-reentrant launcher, one authorized caller, one frame per boot.
        static mut NEXT: usize = 0;
        let index = unsafe { NEXT };
        if rgb > 0xff_ffff || index >= WIDTH as usize * HEIGHT as usize {
            return -22;
        }
        if index == 0 {
            let id: u16;
            unsafe {
                asm!("out dx, ax", in("dx") 0x1ceu16, in("ax") 0u16, options(nostack, preserves_flags));
                asm!("in ax, dx", in("dx") 0x1cfu16, out("ax") id, options(nostack, preserves_flags));
            }
            if !(0xb0c0..=0xb0c5).contains(&id) {
                return -19;
            }
            vbe(4, 0); // Disable while programming geometry.
            vbe(1, WIDTH);
            vbe(2, HEIGHT);
            vbe(3, 32);
            vbe(4, 1); // Banked XRGB8888.
        }
        let offset = index * 4;
        if offset % 65536 == 0 {
            vbe(5, (offset >> 16) as u16);
        }
        unsafe {
            ((0xa0000 + (offset & 0xffff)) as *mut u32).write_volatile(rgb as u32);
            NEXT = index + 1;
        }
        0
    }

    pub(super) fn initialize() {
        // QEMU 16550A, 115200 8N1, polled I/O with receive FIFO enabled.
        for (reg, value) in [(1, 0), (3, 0x80), (0, 1), (1, 0), (3, 3), (2, 7), (4, 3)] {
            out(BRIDGE + reg, value);
        }
    }

    pub(super) fn io(id: usize, op: usize, byte: usize) -> isize {
        // Fixed boot slot 1 alone can use these bench endpoints. No user
        // addresses, port numbers, lengths or hardware waits enter this gate.
        if !(0x120..=0x123).contains(&op) {
            return -38;
        }
        if id != 1 {
            return -1;
        }
        if op == 0x123 {
            return scanout(byte);
        }
        if op == 0x121 {
            let status = input(BRIDGE + 5);
            return if status & 0x1e != 0 {
                -5
            } else if status & 1 != 0 {
                input(BRIDGE) as isize
            } else {
                -11
            };
        }
        if byte != 10 && !(32..=126).contains(&byte) {
            return -22;
        }
        let port = if op == 0x120 { BRIDGE } else { TRACE };
        if input(port + 5) & 0x20 == 0 {
            return -11;
        }
        out(port, byte as u8);
        0
    }
}
