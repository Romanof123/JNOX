//! Single-core reference partition for the Linux interference test.
use crate::{byte, firmware_item, fw_byte, fw_select, hex, hv_halt, line, write};
use core::{arch::asm, ptr};

#[allow(dead_code)]
#[path = "../../kernel/src/task_policy_scheduler.rs"]
mod periodic;
use periodic::{Config, Kind, Scheduler};

const JOBS: usize = 50;
const BASE: u64 = 0x4000_0000;
const VECTOR: u64 = BASE + 4096;
const PERIOD_MS: u64 = 20;
const DEADLINE_MS: u64 = 10;

#[repr(align(4096))]
#[derive(Clone, Copy)]
struct Page([u64; 512]);

// EL2 alone writes these before dispatch. VMID 2 has only five read-only
// pages: EL0 text, the EL1 SVC vector, and three stage-1 translation tables.
static mut PARTITION: [Page; 5] = [Page([0; 512]); 5];
static mut S2: [Page; 3] = [Page([0; 512]); 3];

macro_rules! read_reg {
    ($reg:literal) => {{
        let v: u64;
        unsafe { asm!(concat!("mrs {}, ", $reg), out(reg) v, options(nostack)) };
        v
    }};
}
macro_rules! set_reg {
    ($reg:literal, $v:expr) => {{
        let value: u64 = $v;
        unsafe { asm!(concat!("msr ", $reg, ", {}"), in(reg) value, options(nostack)) }
    }};
}
fn barrier() {
    unsafe { asm!("dsb sy", "isb", options(nostack)) }
}
fn now() -> u64 {
    unsafe { asm!("isb", options(nostack)) }
    read_reg!("cntpct_el0")
}

#[derive(Clone, Copy)]
struct Sample {
    release: u64,
    irq: u64,
    pc: u64,
    mode: u64,
    progress: u64,
    start: u64,
    output: u64,
    completion: u64,
    late: bool,
}

const EMPTY: Sample = Sample {
    release: 0, irq: 0, pc: 0, mode: 0, progress: 0, start: 0, output: 0, completion: 0, late: false,
};
struct Control {
    frequency: u64,
    scheduler: Scheduler<1>,
    samples: [Sample; JOBS],
    saved: [u64; 31],
    system: [u64; 15],
    next: u64,
    job: usize,
    active: bool,
    marker: u64,
}
static mut CONTROL: Control = Control {
    frequency: 0, scheduler: Scheduler::EMPTY, samples: [EMPTY; JOBS], saved: [0; 31],
    system: [0; 15], next: 0, job: 0, active: false, marker: 0,
};

// One CPU. EL2 masks interrupts on entry. No borrow survives an eret.
fn state() -> &'static mut Control {
    unsafe { &mut *(&raw mut CONTROL) }
}

pub fn init() {
    let (key, count) = firmware_item(b"opt/org.jnox/control", 4..=4096).unwrap();
    assert_eq!(count % 4, 0);
    fw_select(key);
    unsafe {
        let pages = &mut *(&raw mut PARTITION);
        let code = pages[0].0.as_mut_ptr().cast::<u8>();
        for i in 0..count {
            code.add(i).write(fw_byte());
        }
        // EL0 AArch64 synchronous exception vector. HVC #0x63 returns to EL2.
        pages[1].0[0x400 / 8] = 0xd4000c62;
        pages[2].0[1] = (BASE + 0x3000) | 3;
        pages[3].0[0] = (BASE + 0x4000) | 3;
        pages[4].0[0] = BASE | (1 << 53) | 0x7c3; // EL0 RX, privileged XN
        pages[4].0[1] = VECTOR | (1 << 54) | 0x783; // EL1 RX only
        let s2 = &mut *(&raw mut S2);
        s2[0].0[1] = (&s2[1] as *const Page as u64) | 3;
        s2[1].0[0] = (&s2[2] as *const Page as u64) | 3;
        for (i, page) in pages.iter().enumerate() {
            let xn = if i >= 2 { 1 << 54 } else { 0 };
            s2[2].0[i] = (page as *const Page as u64) | xn | 0x77f;
        }
        asm!("dsb sy", "ic iallu", "dsb sy", "isb", options(nostack));
        let gic = 0x0800_0000usize;
        ptr::write_volatile((gic + 0x400 + 26) as *mut u8, 0x40);
        ptr::write_volatile((gic + 0x100) as *mut u32, 1 << 26);
    }
    let freq = read_reg!("cntfrq_el0");
    assert!(freq >= 1000 && freq % 1000 == 0);
    state().frequency = freq;
    line(b"CONTROL HZ ", freq);
}

fn arm(at: u64) {
    set_reg!("cnthp_cval_el2", at);
    set_reg!("cnthp_ctl_el2", 1);
    barrier();
}

// The marker starts the bench once, after Linux has reached PID 1. It
// cannot extend, acknowledge or suppress any of the subsequent deadlines.
pub fn console(c: u8) {
    let s = state();
    if s.next != 0 { return; }
    s.marker = (s.marker << 8) | u64::from(c);
    if s.marker == u64::from_be_bytes(*b"LOAD-ON!") {
        let ms = s.frequency / 1000;
        s.next = now() + 100 * ms;
        assert!(s.scheduler.reset(s.next, |_| Config {
            period: PERIOD_MS * ms, priority: 8, deadline: DEADLINE_MS * ms, watchdog: None,
        }));
        arm(s.next);
    }
}

pub fn active() -> bool { state().active }

pub fn preempt(regs: &mut [u64; 31]) {
    let irq = now();
    let s = state();
    assert!(!s.active && s.job < JOBS && irq >= s.next);
    let sample = &mut s.samples[s.job];
    sample.release = s.next;
    sample.irq = irq;
    sample.mode = read_reg!("spsr_el2");
    sample.pc = read_reg!("elr_el2");
    sample.progress = regs[19];
    s.scheduler.advance(irq, |e| match e.kind {
        Kind::Release => assert_eq!(e.at, sample.release),
        Kind::DeadlineMiss => sample.late = true,
        _ => unreachable!(),
    });
    assert_eq!(s.scheduler.pick(), Some(0));
    s.saved = *regs;
    s.system = [
        read_reg!("vttbr_el2"), read_reg!("sctlr_el1"), read_reg!("ttbr0_el1"),
        read_reg!("ttbr1_el1"), read_reg!("tcr_el1"), read_reg!("mair_el1"),
        read_reg!("vbar_el1"), read_reg!("cntkctl_el1"), read_reg!("spsr_el1"),
        read_reg!("elr_el1"), read_reg!("esr_el1"), read_reg!("far_el1"),
        read_reg!("sp_el0"), read_reg!("sp_el1"), read_reg!("contextidr_el1"),
    ];
    set_reg!("sctlr_el1", 0x30d00800);
    barrier();
    set_reg!("vttbr_el2", (2 << 48) | (&raw const S2) as u64);
    set_reg!("ttbr0_el1", BASE + 0x2000);
    set_reg!("ttbr1_el1", 0);
    set_reg!("tcr_el1", (2 << 32) | (1 << 23) | (2 << 30) | (25 << 16) | 0x3519);
    set_reg!("mair_el1", 0xff);
    set_reg!("vbar_el1", VECTOR);
    set_reg!("cntkctl_el1", 1);
    set_reg!("sp_el0", 0);
    set_reg!("sp_el1", 0);
    set_reg!("contextidr_el1", 0);
    barrier();
    set_reg!("sctlr_el1", 0x30d00801);
    set_reg!("elr_el2", BASE);
    set_reg!("spsr_el2", 0x3c0);
    barrier();
    regs.fill(0);
    regs[0] = s.job as u64 + 1;
    regs[1] = s.frequency / 1000;
    s.active = true;
}

pub fn returned(regs: &mut [u64; 31], esr: u64, pc: u64, spsr: u64) {
    let completion = now();
    let s = state();
    let svc = read_reg!("esr_el1");
    if esr >> 26 != 0x16 || esr & 0xffff != 0x63 || pc != VECTOR + 0x404
        || spsr & 31 != 5 || svc >> 26 != 0x15 || svc & 0xffff != 0x42
        || read_reg!("spsr_el1") & 31 != 0 {
        line(b"CONTROL TRAP ", esr);
        line(b"CONTROL PC ", pc);
        line(b"CONTROL ESR1 ", svc);
        unsafe { hv_halt() }
    }
    let sample = &mut s.samples[s.job];
    sample.start = regs[0];
    sample.output = regs[1];
    sample.completion = completion;
    assert!(s.scheduler.complete(0, completion, |e| match e.kind {
        Kind::DeadlineMiss => sample.late = true,
        Kind::Complete => (),
        _ => unreachable!(),
    }));
    s.job += 1;
    if s.job == JOBS || sample.late {
        for (i, r) in s.samples[..s.job].iter().enumerate() {
            write(b"CONTROL JOB");
            for field in [i as u64 + 1, r.release, r.irq, r.pc, r.mode, r.progress,
                          r.start, r.output, r.completion, r.late as u64] {
                byte(b' ');
                hex(field);
            }
            byte(b'\n');
        }
        write(b"CONTROL STOP EL2\n");
        unsafe { hv_halt() }
    }
    set_reg!("sctlr_el1", 0x30d00800);
    barrier();
    let saved = s.system;
    set_reg!("vttbr_el2", saved[0]);
    set_reg!("ttbr0_el1", saved[2]);
    set_reg!("ttbr1_el1", saved[3]);
    set_reg!("tcr_el1", saved[4]);
    set_reg!("mair_el1", saved[5]);
    set_reg!("vbar_el1", saved[6]);
    set_reg!("cntkctl_el1", saved[7]);
    set_reg!("spsr_el1", saved[8]);
    set_reg!("elr_el1", saved[9]);
    set_reg!("esr_el1", saved[10]);
    set_reg!("far_el1", saved[11]);
    set_reg!("sp_el0", saved[12]);
    set_reg!("sp_el1", saved[13]);
    set_reg!("contextidr_el1", saved[14]);
    barrier();
    set_reg!("sctlr_el1", saved[1]);
    set_reg!("elr_el2", sample.pc);
    set_reg!("spsr_el2", sample.mode);
    barrier();
    *regs = s.saved;
    s.active = false;
    s.next += PERIOD_MS * (s.frequency / 1000);
    arm(s.next);
}
