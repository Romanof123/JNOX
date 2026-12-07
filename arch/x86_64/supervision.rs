//! One serialized PC scheduling domain. Two independently loaded processes
//! share the synchronous IPC implementation and the native periodic-job monitor.
use super::{Frame, STACK_BYTES, hex, initial_frame, multiboot, regs, stack_base, super_clock};
use crate::{out, serial, start_timer, sync_ipc::SyncIpc, user_arch as arch, x86_trap};

#[allow(dead_code)]
#[path = "../../kernel/src/task_policy_scheduler.rs"]
mod periodic;
use periodic::{Config, Kind, Scheduler};

const CONFIG: [Config; 2] = [
    Config {
        priority: 8,
        period: 40_000,
        deadline: 30_000,
        watchdog: None,
    },
    Config {
        priority: 7,
        period: 80_000,
        deadline: 55_000,
        watchdog: None,
    },
];
const JOBS: [usize; 2] = [8, 4];

#[derive(Clone, Copy)]
struct Record {
    tag: &'static [u8],
    id: usize,
    job: usize,
    now: u64,
    value: u64,
}

struct Log {
    rows: [Record; 128],
    used: usize,
}

impl Log {
    fn push(&mut self, tag: &'static [u8], id: usize, job: usize, now: u64, value: u64) {
        self.rows[self.used] = Record {
            tag,
            id,
            job,
            now,
            value,
        };
        self.used += 1;
    }

    fn print(&self) {
        for row in &self.rows[..self.used] {
            serial(b"EV ");
            serial(row.tag);
            fields(&[row.id as u64, row.job as u64, row.now, row.value]);
        }
    }
}

fn fields(values: &[u64]) {
    for &v in values {
        serial(b" ");
        hex(v as usize);
    }
    serial(b"\n");
}

struct Process {
    monitor: Scheduler<1>,
    frame: usize,
    job: usize,
    deadline: u64,
    waiting: bool,
    delivered: bool,
    started: bool,
    completed: bool,
    missed: bool,
    exited: bool,
}

impl Process {
    const NEW: Self = Self {
        monitor: Scheduler::EMPTY,
        frame: 0,
        job: 0,
        deadline: 0,
        waiting: false,
        delivered: false,
        started: false,
        completed: false,
        missed: false,
        exited: false,
    };

    fn advance(&mut self, id: usize, now: u64, irq: bool, log: &mut Log) {
        if self.exited || (self.job == JOBS[id] && self.completed) {
            return;
        }
        self.monitor.advance(now, |event| match event.kind {
            Kind::Release => {
                self.job += 1;
                self.deadline = event.at + CONFIG[id].deadline;
                self.delivered = false;
                self.started = false;
                self.completed = false;
                self.missed = false;
                log.push(b"RELEASE", id, self.job, now, event.at);
            }
            Kind::DeadlineMiss => {
                self.missed = true;
                log.push(
                    if irq { b"MISS_IRQ" } else { b"MISS" },
                    id,
                    self.job,
                    now,
                    self.deadline,
                );
            }
            _ => unreachable!(),
        });
        // The job monitor deliberately leaves a missed job running. In this
        // continue-on-miss profile the user's WAIT relinquishes that job.
        // Re-arm on its original phase without manufacturing a completion.
        if self.missed && self.waiting && self.job < JOBS[id] {
            let next = self.deadline - CONFIG[id].deadline + CONFIG[id].period;
            assert!(self.monitor.reset(next, |_| CONFIG[id]));
            self.missed = false;
        }
        if self.waiting && self.job > 0 && !self.delivered {
            unsafe {
                (*(self.frame as *mut Frame)).registers[regs::RAX] = self.job;
            }
            self.waiting = false;
            self.delivered = true;
        }
    }
}

struct Domain {
    processes: [Process; 2],
    ipc: SyncIpc<2>,
    current: Option<usize>,
    epoch: u64,
    log: Log,
}

static mut DOMAIN: Domain = Domain {
    processes: [const { Process::NEW }; 2],
    ipc: SyncIpc::new([0b10, 0]),
    current: Some(0),
    epoch: 0,
    log: Log {
        rows: [Record {
            tag: b"",
            id: 0,
            job: 0,
            now: 0,
            value: 0,
        }; 128],
        used: 0,
    },
};

pub(crate) fn run(info: usize) -> ! {
    let modules = multiboot::modules(info);
    let mode = if multiboot::omission(info) { 2 } else { 1 };
    serial(b"SUPERVISION\n");
    for (id, cfg) in CONFIG.iter().enumerate() {
        serial(b"CFG");
        fields(&[id as u64, cfg.period, cfg.deadline, JOBS[id] as u64]);
    }
    // Before x86_enter, interrupts are masked and the bootstrap CR3 still
    // maps the external modules. No static borrow crosses a context switch.
    unsafe {
        arch::initialize();
        for (id, name) in [b"rust".as_slice(), b"c"].into_iter().enumerate() {
            let (entry, argv) = arch::load_app(id, modules[id], name, mode).unwrap();
            let ptr = initial_frame(stack_base(id), entry as *const ()) as *mut Frame;
            (*ptr).cs = arch::USER_CS;
            (*ptr).ss = arch::USER_SS;
            (*ptr).rsp = arch::USER_STACK_TOP - 8;
            (*ptr).flags |= 1 << 9;
            (*ptr).registers[regs::RDI] = 2;
            (*ptr).registers[regs::RSI] = argv;
            DOMAIN.processes[id].frame = ptr as usize;
        }
        super_clock::init();
        start_timer();
        let epoch = super_clock::now() + 30_000;
        DOMAIN.epoch = epoch;
        for (id, process) in (&mut *(&raw mut DOMAIN.processes)).iter_mut().enumerate() {
            assert!(process.monitor.reset(epoch, |_| CONFIG[id]));
        }
        arch::activate(0, stack_base(0) + STACK_BYTES);
        super::x86_enter(DOMAIN.processes[0].frame)
    }
}

impl Domain {
    fn finish_ipc(&mut self) {
        for id in 0..2 {
            if let Some(done) = self.ipc.take(id) {
                let regs = unsafe { &mut (*(self.processes[id].frame as *mut Frame)).registers };
                regs[regs::RAX] = done.status as usize;
                regs[regs::RDI] = done.x1 as usize;
                regs[regs::RSI] = done.x2 as usize;
            }
        }
    }

    fn syscall(&mut self, id: usize, now: u64) {
        let p = &mut self.processes[id];
        let frame = p.frame as *mut Frame;
        let (op, a, b) = unsafe {
            let regs = &(*frame).registers;
            (regs[regs::RAX], regs[regs::RDI], regs[regs::RSI] as u64)
        };
        // Only the kernel-selected current process owns this saved frame.
        // An app supplies a generation, never the identity to complete.
        let own_job = a == p.job && p.job != 0 && p.delivered;
        let result: Result<(), i32> = match op {
            0x110 if p.job < JOBS[id] || !p.delivered => {
                p.waiting = true;
                Ok(())
            }
            0x112 if own_job && !p.started => {
                p.started = true;
                self.log.push(b"START", id, p.job, now, p.deadline);
                Ok(())
            }
            0x111 if own_job && p.started && !p.completed && !p.missed => {
                assert!(
                    p.monitor
                        .complete(0, now, |event| assert_eq!(event.kind, Kind::Complete))
                );
                p.completed = true;
                self.log.push(b"COMPLETE", id, p.job, now, p.deadline);
                Ok(())
            }
            0x113 if own_job && p.started => {
                self.log.push(b"WORD", id, p.job, now, b);
                Ok(())
            }
            21 | 22 | 23 if p.started && !p.completed => match op {
                21 => self.ipc.call(id, a, b, u64::MAX, now).inspect(|_| {
                    self.log.push(b"CALL", id, p.job, now, b);
                }),
                22 => self.ipc.receive(id, now),
                _ => self.ipc.reply(id, a as u64, b, now).inspect(|_| {
                    self.log.push(b"REPLY", id, p.job, now, b);
                }),
            },
            0x100 => {
                self.log.push(b"EXIT", id, p.job, now, a as u64);
                p.exited = true;
                self.ipc.exit(id, now);
                Ok(())
            }
            _ => Err(-22),
        };
        unsafe {
            (*frame).registers[regs::RAX] = result.err().unwrap_or(0) as usize;
        }
        self.finish_ipc();
    }
}

#[unsafe(no_mangle)]
unsafe extern "C" fn x86_dispatch(frame: *mut Frame) -> usize {
    let now = super_clock::now();
    let s = unsafe { &mut *(&raw mut DOMAIN) };
    let old = s.current;
    let irq = unsafe { (*frame).reason == 0 };
    if let Some(id) = old {
        assert_eq!(arch::active_root(), arch::root_pa(id));
        assert_eq!(
            frame as usize + size_of::<Frame>(),
            stack_base(id) + STACK_BYTES
        );
        assert_eq!(arch::rsp0(), stack_base(id) + STACK_BYTES);
        assert_eq!(
            unsafe { ((*frame).cs, (*frame).ss) },
            (arch::USER_CS, arch::USER_SS)
        );
        s.processes[id].frame = frame as usize;
    } else {
        assert!(irq);
        assert_eq!(
            unsafe { (*frame).rip },
            super::x86_idle_woke as *const () as usize
        );
    }
    if irq {
        out(0x20, 0x20);
    }
    for (id, p) in s.processes.iter_mut().enumerate() {
        p.advance(id, now, irq, &mut s.log);
    }
    if !irq {
        assert_eq!(unsafe { (*frame).reason }, 3);
        let id = old.unwrap();
        s.syscall(id, now);
        s.processes[id].advance(id, now, false, &mut s.log);
    }
    if s.processes.iter().all(|p| p.exited) {
        s.log.print();
        serial(b"JNOX x86_64 READY\n");
        out(0xf4, 0x10);
        unsafe { x86_trap() }
    }
    if now > s.epoch + 2_000_000 {
        s.log.print();
        panic!("incomplete supervision workload");
    }
    s.current = (0..2)
        .filter(|&id| !s.processes[id].exited && !s.processes[id].waiting && !s.ipc.blocked(id))
        .max_by_key(|&id| CONFIG[id].priority);
    if let Some(id) = s.current {
        unsafe {
            arch::activate(id, stack_base(id) + STACK_BYTES);
        }
        return s.processes[id].frame;
    }
    if old.is_none() {
        return frame as usize;
    }
    let idle_base = (&raw mut super::x86_idle_stack) as usize;
    unsafe { initial_frame(idle_base, super::x86_idle as *const ()) }
}
