//! One read-only virtio-blk sector for the single-core, identity-addressed NS bench.
//! Split-ring layout and negotiation follow the native driver in JNOX PR #480.
use core::{arch::asm, mem, ptr};

const MMIO: usize = 0x0a00_0000;
const QUEUE_SIZE: usize = 8;
const SECTOR: usize = 512;
const CONFIG_LBA: u64 = 1;
const READ_ONLY: u32 = 1 << 5;
const FEATURES_OK: u32 = 1 | 2 | 8;
const DRIVER_OK: u32 = FEATURES_OK | 4;
const PROTOCOL: i32 = -71;

#[repr(C)]
struct Descriptor {
    address: u64,
    length: u32,
    flags: u16,
    next: u16,
}
#[repr(C)]
struct UsedEntry {
    id: u32,
    length: u32,
}
#[repr(C)]
struct Available {
    flags: u16,
    index: u16,
    ring: [u16; QUEUE_SIZE],
    used_event: u16,
}
#[repr(C)]
struct Used {
    flags: u16,
    index: u16,
    ring: [UsedEntry; QUEUE_SIZE],
    available_event: u16,
}
#[repr(C, align(16))]
struct Request {
    operation: u32,
    reserved: u32,
    sector: u64,
}
#[repr(C, align(4096))]
struct Queue {
    descriptors: [Descriptor; QUEUE_SIZE],
    available: Available,
    used: Used,
    request: Request,
    data: [u8; SECTOR],
    status: u8,
}

const _: () = assert!(
    mem::size_of::<Descriptor>() == 16
        && mem::size_of::<UsedEntry>() == 8
        && mem::size_of::<Request>() == 16
        && mem::offset_of!(Queue, used) % 4 == 0
        && mem::offset_of!(Queue, data) % 16 == 0
        && mem::size_of::<Queue>() == 4096
);

// Startup zeroes BSS before the first call. No DMA address refers to the
// caller's stack. Even after a timeout the queue and all its buffers stay live.
#[unsafe(no_mangle)]
static mut jnox_tee_media_queue: Queue = unsafe { mem::zeroed() };

fn fence() {
    unsafe { asm!("dmb sy", options(nostack, preserves_flags)) }
}

#[derive(Clone, Copy)]
struct Transport(usize);

impl Transport {
    fn read(self, offset: usize) -> u32 {
        unsafe { ((self.0 + offset) as *const u32).read_volatile() }
    }

    fn write(self, offset: usize, value: u32) {
        unsafe { ((self.0 + offset) as *mut u32).write_volatile(value) };
        fence();
    }

    fn address(self, offset: usize, address: usize) {
        self.write(offset, address as u32);
        self.write(offset + 4, (address >> 32) as u32);
    }

    fn find() -> Result<Self, i32> {
        let mut found = None;
        for base in (MMIO..MMIO + 0x4000).step_by(0x200) {
            let t = Self(base);
            if t.read(0) == 0x7472_6976 && t.read(4) == 2 && t.read(8) == 2 {
                if found.replace(t).is_some() {
                    return Err(PROTOCOL);
                }
            }
        }
        found.ok_or(-19)
    }

    fn check_capacity(self) -> Result<(), i32> {
        for _ in 0..4 {
            let generation = self.read(0xfc);
            fence();
            let lo = self.read(0x100);
            let hi = self.read(0x104);
            fence();
            if self.read(0xfc) == generation {
                let sectors = (u64::from(hi) << 32) | u64::from(lo);
                return if sectors > CONFIG_LBA {
                    Ok(())
                } else {
                    Err(-34)
                };
            }
        }
        Err(PROTOCOL)
    }

    fn configure(self) -> Result<(), i32> {
        self.write(0x70, 0);
        if !(0..1024).any(|_| self.read(0x70) == 0) {
            return Err(PROTOCOL);
        }
        self.write(0x70, 1);
        self.write(0x70, 3);
        for (bank, feature, error) in [(0, READ_ONLY, -30), (1, 1, -19)] {
            self.write(0x14, bank);
            if self.read(0x10) & feature != feature {
                return Err(error);
            }
            self.write(0x24, bank);
            self.write(0x20, feature);
        }
        self.write(0x70, FEATURES_OK);
        if self.read(0x70) != FEATURES_OK {
            return Err(PROTOCOL);
        }
        self.check_capacity()?;
        self.write(0x30, 0);
        if self.read(0x44) != 0 || self.read(0x34) < QUEUE_SIZE as u32 {
            return Err(PROTOCOL);
        }
        let q = &raw mut jnox_tee_media_queue;
        unsafe {
            let chain = [
                Descriptor {
                    address: (&raw const (*q).request) as u64,
                    length: 16,
                    flags: 1,
                    next: 1,
                },
                Descriptor {
                    address: (&raw mut (*q).data) as u64,
                    length: SECTOR as u32,
                    flags: 3,
                    next: 2,
                },
                Descriptor {
                    address: (&raw mut (*q).status) as u64,
                    length: 1,
                    flags: 2,
                    next: 0,
                },
            ];
            for (index, entry) in chain.into_iter().enumerate() {
                (&raw mut (*q).descriptors[index]).write_volatile(entry);
            }
            (&raw mut (*q).available.flags).write_volatile(1); // poll completions
            fence();
            self.write(0x38, QUEUE_SIZE as u32);
            self.address(0x80, (&raw const (*q).descriptors) as usize);
            self.address(0x90, (&raw const (*q).available) as usize);
            self.address(0xa0, (&raw const (*q).used) as usize);
        }
        self.write(0x44, 1);
        if self.read(0x44) != 1 {
            return Err(PROTOCOL);
        }
        self.write(0x70, DRIVER_OK);
        if self.read(0x70) != DRIVER_OK {
            return Err(PROTOCOL);
        }
        Ok(())
    }

    fn read_config(self) -> Result<[u8; SECTOR], i32> {
        let q = &raw mut jnox_tee_media_queue;
        let hz: u64;
        unsafe {
            asm!("mrs {}, cntfrq_el0", out(reg) hz, options(nomem, nostack, preserves_flags))
        };
        if hz < 50 || self.read(0x70) != DRIVER_OK {
            return Err(PROTOCOL);
        }
        let start = counter();
        unsafe {
            (&raw mut (*q).request).write_volatile(Request {
                operation: 0,
                reserved: 0,
                sector: CONFIG_LBA,
            });
            (&raw mut (*q).status).write_volatile(0xff);
            (&raw mut (*q).available.ring[0]).write_volatile(0);
            fence();
            (&raw mut (*q).available.index).write_volatile(1);
        }
        fence();
        self.write(0x50, 0);

        // The secure read budget is 20 ms. A second finite bound covers a
        // stopped counter. An outstanding device request is never recycled.
        for _ in 0..65_536 {
            if self.read(0x70) != DRIVER_OK {
                return Err(PROTOCOL);
            }
            match unsafe { (&raw const (*q).used.index).read_volatile() } {
                1 => {
                    fence(); // acquire the device's used entry, status and data
                    let used = unsafe { (&raw const (*q).used.ring[0]).read_volatile() };
                    let status = unsafe { (&raw const (*q).status).read_volatile() };
                    if used.id != 0 || used.length != SECTOR as u32 + 1 {
                        return Err(PROTOCOL);
                    }
                    let isr = self.read(0x60) & 3;
                    if isr != 0 {
                        self.write(0x64, isr);
                    }
                    return match status {
                        0 => Ok(unsafe { ptr::read_volatile(&raw const (*q).data) }),
                        1 => Err(-5), // VIRTIO_BLK_S_IOERR
                        _ => Err(PROTOCOL),
                    };
                }
                0 => {}
                _ => return Err(PROTOCOL),
            }
            let elapsed = counter().checked_sub(start).ok_or(PROTOCOL)?;
            if elapsed >= hz / 50 {
                break;
            }
            core::hint::spin_loop();
        }
        Err(-110)
    }
}

fn counter() -> u64 {
    let ticks;
    unsafe { asm!("isb", "mrs {}, cntpct_el0", out(reg) ticks, options(nostack, preserves_flags)) };
    ticks
}

#[derive(Clone, Copy)]
enum State {
    Cold,
    Claimed,
    Ready(Transport),
    Failed(i32),
}
static mut STATE: State = State::Cold;

// The probe runs on PE0 before scheduling, with exceptions masked, translation
// off and the D-cache off. VA equals PA and DMA needs no cache maintenance.
fn check_context() -> Result<(), i32> {
    let (mpidr, daif, sctlr): (u64, u64, u64);
    unsafe {
        asm!("mrs {}, mpidr_el1", "mrs {}, daif", "mrs {}, sctlr_el1",
             out(reg) mpidr, out(reg) daif, out(reg) sctlr, options(nomem, nostack, preserves_flags));
    }
    if mpidr & 0xff00_ffffff != 0 || daif & 0x3c0 != 0x3c0 || sctlr & 5 != 0 {
        return Err(PROTOCOL);
    }
    Ok(())
}

/// Negotiate before starting the secure deadline. No head is published here.
pub(crate) fn prepare_config_disk() -> Result<(), i32> {
    check_context()?;
    // Every state access is by the sole masked boot CPU. Claim before MMIO.
    match unsafe { STATE } {
        State::Cold => {}
        State::Claimed => return Err(-16),
        State::Ready(_) => return Ok(()),
        State::Failed(error) => return Err(error),
    }
    unsafe { STATE = State::Claimed };
    let result = Transport::find().and_then(|t| t.configure().map(|()| t));
    unsafe {
        STATE = match result {
            Ok(t) => State::Ready(t),
            Err(error) => State::Failed(error),
        }
    };
    result.map(|_| ())
}

/// Submit at most one VIRTIO_BLK_T_IN at LBA 1 during this boot.
pub(crate) fn read_config_sector() -> Result<[u8; SECTOR], i32> {
    prepare_config_disk()?;
    let State::Ready(device) = (unsafe { STATE }) else {
        return Err(-16);
    };
    unsafe { STATE = State::Claimed };
    device.read_config()
}
