//! One serialized PC scheduling domain. Two independently loaded processes
//! share the synchronous IPC implementation and the native periodic-job monitor.
use super::{Frame, STACK_BYTES, hex, initial_frame, multiboot, regs, stack_base, super_clock};
use crate::{out, serial, start_timer, sync_ipc::SyncIpc, user_arch as arch, x86_trap};

#[allow(dead_code)]
#[path = "../../kernel/src/task_policy_scheduler.rs"]
mod periodic;
use super::super_policy::DeadlineAction;
use periodic::{Config, Kind, Scheduler};

#[derive(Clone, Copy, PartialEq)]
enum Monitoring {
    Legacy,
    Off,
    IsolateAfter(u64),
}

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
    config: Config,
    monitoring: Monitoring,
    deadline_action: DeadlineAction,
    frame: usize,
    job: usize,
    deadline: u64,
    waiting: bool,
    delivered: bool,
    started: bool,
    completed: bool,
    missed: bool,
    relinquished: bool,
    exited: bool,
}

impl Process {
    const NEW: Self = Self {
        monitor: Scheduler::EMPTY,
        config: CONFIG[0],
        monitoring: Monitoring::Legacy,
        deadline_action: DeadlineAction::Report,
        frame: 0,
        job: 0,
        deadline: 0,
        waiting: false,
        delivered: false,
        started: false,
        completed: false,
        missed: false,
        relinquished: false,
        exited: false,
    };

    fn advance(&mut self, id: usize, now: u64, irq: bool, log: &mut Log) {
        if self.exited || (self.job == JOBS[id] && self.completed) {
            return;
        }
        self.monitor.advance(now, |event| match event.kind {
            Kind::Release => {
                self.job += 1;
                self.deadline = event.at + self.config.deadline;
                self.delivered = false;
                self.started = false;
                self.completed = false;
                self.missed = false;
                self.relinquished = false;
                log.push(b"RELEASE", id, self.job, now, event.at);
            }
            Kind::DeadlineMiss => {
                self.missed = true;
                if self.deadline_action != DeadlineAction::Off {
                    log.push(
                        if irq { b"MISS_IRQ" } else { b"MISS" },
                        id,
                        self.job,
                        now,
                        self.deadline,
                    );
                }
            }
            _ => unreachable!(),
        });
        // The job monitor deliberately leaves a missed job running. In this
        // continue-on-miss profile the user's WAIT relinquishes that job.
        // Re-arm on its original phase without manufacturing a completion.
        let can_relinquish = match self.monitoring {
            Monitoring::Legacy => self.missed,
            Monitoring::Off => match self.deadline_action {
                DeadlineAction::Off => true,
                DeadlineAction::Report => self.missed,
                DeadlineAction::Isolate => false,
            },
            Monitoring::IsolateAfter(_) => false,
        };
        if can_relinquish
            && self.waiting
            && self.delivered
            && !self.completed
            && !self.relinquished
            && self.job < JOBS[id]
        {
            let next = self.deadline - self.config.deadline + self.config.period;
            assert!(self.monitor.reset(next, |_| self.config));
            self.relinquished = true;
        }
        if self.waiting && self.job > 0 && !self.delivered {
            unsafe {
                (*(self.frame as *mut Frame)).registers[regs::RAX] = self.job;
            }
            self.waiting = false;
            self.delivered = true;
        }
    }

    fn expired_cutoff(&self, now: u64) -> Option<u64> {
        if self.exited || self.job == 0 || self.completed {
            return None;
        }
        let cutoff = if self.deadline_action == DeadlineAction::Isolate {
            self.deadline
        } else if let Monitoring::IsolateAfter(limit) = self.monitoring {
            self.deadline - self.config.deadline + limit
        } else {
            return None;
        };
        (now > cutoff).then_some(cutoff)
    }
}

struct Domain {
    processes: [Process; 2],
    ipc: SyncIpc<2>,
    current: Option<usize>,
    epoch: u64,
    stop_after: u64,
    supervisor_root: usize,
    log: Log,
}

static mut DOMAIN: Domain = Domain {
    processes: [const { Process::NEW }; 2],
    ipc: SyncIpc::new([0b10, 0]),
    current: Some(0),
    epoch: 0,
    stop_after: 2_000_000,
    supervisor_root: 0,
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
    let (modules, policy_bytes) = multiboot::workload(info);
    let policy = policy_bytes.map(|bytes| {
        super::super_policy::decode(bytes).expect("invalid external supervision policy")
    });
    let mode = multiboot::mode(info);
    serial(b"SUPERVISION\n");
    let cfgs = match policy {
        Some(rows) => rows.map(|row| Config {
            priority: row.priority,
            period: row.period_us,
            deadline: row.deadline_us,
            watchdog: None,
        }),
        None => CONFIG,
    };
    for (id, cfg) in cfgs.iter().enumerate() {
        serial(b"CFG");
        fields(&[id as u64, cfg.period, cfg.deadline, JOBS[id] as u64]);
    }
    if let Some(rows) = policy {
        for (id, row) in rows.iter().enumerate() {
            serial(b"POL");
            fields(&[
                id as u64,
                row.period_us,
                row.deadline_us,
                row.fault_us.unwrap_or(0),
                row.priority as u64,
            ]);
        }
    }
    if policy_bytes.is_some_and(|bytes| bytes.starts_with(b"XSP2")) {
        for (id, row) in policy.unwrap().iter().enumerate() {
            serial(b"DLA");
            fields(&[id as u64, row.deadline_action as u64]);
        }
    }
    // Before x86_enter, interrupts are masked and the bootstrap CR3 still
    // maps the external modules. No static borrow crosses a context switch.
    unsafe {
        DOMAIN.supervisor_root = arch::active_root();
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
            process.config = cfgs[id];
            if let Some(rows) = policy {
                process.deadline_action = rows[id].deadline_action;
                process.monitoring = rows[id]
                    .fault_us
                    .map_or(Monitoring::Off, Monitoring::IsolateAfter);
            }
            assert!(process.monitor.reset(epoch, |_| process.config));
        }
        if policy.is_some() {
            DOMAIN.stop_after = cfgs
                .iter()
                .enumerate()
                .map(|(id, cfg)| cfg.period * JOBS[id] as u64)
                .max()
                .unwrap()
                + 2_000_000;
        }
        arch::activate(0, stack_base(0) + STACK_BYTES);
        super::x86_enter(DOMAIN.processes[0].frame)
    }
}

impl Domain {
    fn service_time(&mut self, irq: bool) -> u64 {
        loop {
            let now = super_clock::now();
            for (id, process) in self.processes.iter_mut().enumerate() {
                process.advance(id, now, irq, &mut self.log);
            }
            let due = self
                .processes
                .iter()
                .enumerate()
                .find_map(|(id, p)| p.expired_cutoff(now).map(|cutoff| (id, cutoff)));
            let Some((id, cutoff)) = due else { return now };
            let job = self.processes[id].job;
            if irq {
                let owner = self.current.map_or(u64::MAX, |v| v as u64);
                self.log.push(b"CPU_IRQ", id, job, now, owner);
                self.log
                    .push(b"BLOCKED_IRQ", id, job, now, self.ipc.blocked(id) as u64);
                self.log.push(
                    b"PEER_BLOCKED_IRQ",
                    id,
                    job,
                    now,
                    self.ipc.blocked(1 - id) as u64,
                );
            }
            self.log.push(b"FAULT", id, job, now, cutoff);
            self.processes[id].exited = true;
            self.ipc.exit(id, now);
            self.finish_ipc();
            // We may still be on the victim's privileged entry stack. Keep
            // that stack mapped until the assembly return selects a survivor.
            unsafe {
                if arch::active_root() == arch::root_pa(id) {
                    arch::switch_root(self.supervisor_root);
                }
                arch::release_app(id);
            }
            self.processes[id].frame = 0;
            self.log
                .push(b"ISOLATED", id, job, super_clock::now(), cutoff);
        }
    }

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
            0x111
                if own_job
                    && p.started
                    && !p.completed
                    && (!p.missed || p.monitoring != Monitoring::Legacy) =>
            {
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
            0x114..=0x116 if own_job && p.started && !p.completed => {
                let label: &[u8] = match op {
                    0x114 => b"ERR",
                    0x115 => b"SPIN",
                    _ => b"BLOCK",
                };
                self.log.push(label, id, p.job, now, b);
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
            0x100 if a != 0 || p.completed || (p.monitoring == Monitoring::Off && p.deadline_action == DeadlineAction::Off) => {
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
    let now = s.service_time(irq);
    if !irq && !s.processes[old.unwrap()].exited {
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
    if now > s.epoch + s.stop_after {
        s.log.print();
        panic!("incomplete supervision workload");
    }
    s.current = (0..2)
        .filter(|&id| !s.processes[id].exited && !s.processes[id].waiting && !s.ipc.blocked(id))
        .max_by_key(|&id| s.processes[id].config.priority);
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
