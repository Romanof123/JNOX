#![no_std]
#![no_main]

use core::arch::asm;
use core::panic::PanicInfo;
use core::ptr::{read_volatile, write_volatile};

const WAIT: usize = 0x110;
const COMPLETE: usize = 0x111;
const START: usize = 0x112;
const WORD: usize = 0x113;
const IPC_ERROR: usize = 0x114;
const CALL: usize = 21;

// The process keeps its own sequence in its private writable segment.
static mut LAST_JOB: usize = 0;

fn syscall(mut op: usize, mut arg: usize, word: usize) -> (usize, usize) {
    unsafe {
        asm!("int 0x32", inout("rax") op, inout("rdi") arg, inout("rsi") word => _);
    }
    (op, arg)
}

fn exit(status: usize) -> ! {
    unsafe {
        asm!("int 0x32", "ud2", in("rax") 0x100usize, in("rdi") status, options(noreturn));
    }
}

#[panic_handler]
fn panic(_: &PanicInfo) -> ! {
    exit(0xe0)
}

#[no_mangle]
pub unsafe extern "C" fn _start(argc: usize, argv: *const *const u8) -> ! {
    if argc != 2 || argv.is_null() || !(*argv.add(2)).is_null() {
        exit(0xe1);
    }
    let name = *argv;
    let mode = *argv.add(1);
    if name.is_null() || mode.is_null() || !matches!(*mode, b'1'..=b'4') || *mode.add(1) != 0 {
        exit(0xe1);
    }
    for (offset, expected) in b"rust\0".iter().enumerate() {
        if *name.add(offset) != *expected {
            exit(0xe1);
        }
    }

    let peer_fault_mode = matches!(*mode, b'2'..=b'4');
    let mut exchanged = false;
    for expected_job in 1..=8 {
        let (job, _) = syscall(WAIT, 0, 0);
        if syscall(START, job, 0).0 != 0 || job != expected_job {
            exit(0xe2);
        }
        if read_volatile(&raw const LAST_JOB) != job - 1 {
            exit(0xe3);
        }
        write_volatile(&raw mut LAST_JOB, job);
        if job % 2 == 1 {
            let (status, reply) = syscall(CALL, 1, 0xa000 + job);
            match status as isize {
                0 if reply == 0xb000 + job => {
                    if syscall(WORD, job, reply).0 != 0 {
                        exit(0xe5);
                    }
                    exchanged = true;
                }
                -32 if peer_fault_mode && exchanged => {
                    if syscall(IPC_ERROR, job, status).0 != 0 {
                        exit(0xe5);
                    }
                }
                _ => exit(0xe4),
            }
        }
        if syscall(COMPLETE, job, 0).0 != 0 {
            exit(0xe6);
        }
    }
    exit(0)
}
