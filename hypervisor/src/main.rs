#![no_std]
#![no_main]

use core::{arch::{asm, global_asm}, panic::PanicInfo, ptr};
#[cfg(not(feature = "linux-guest"))]
mod image;
#[cfg(feature = "linux-guest")]
mod linux;
mod stage2;
#[cfg(feature = "control-bench")]
mod control;
#[cfg(not(feature = "linux-guest"))]
mod timer;

global_asm!(include_str!("entry.S"), options(raw));

const UART: usize = 0x0900_0000;
const FW_CFG: usize = 0x0902_0000;
#[cfg(not(feature = "linux-guest"))]
const MAX_ELF: usize = 16 * 1024 * 1024;
#[cfg(not(feature = "linux-guest"))]
static mut ELF: [u8; MAX_ELF] = [0; MAX_ELF];
static mut LINE_START: bool = true;
#[cfg(not(feature = "linux-guest"))]
static mut GUEST_IMAGE: Option<image::Image<'static>> = None;
#[cfg(not(feature = "linux-guest"))]
static mut TIMER_TICKS: u32 = 0;

unsafe extern "C" {
    fn hv_enter_guest(entry: usize, boot_argument: usize);
    fn hv_halt() -> !;
}

fn byte(value: u8) {
    // Physical console is owned by EL2; its stage-2 address is unmapped.
    unsafe {
        while ptr::read_volatile((UART + 0x18) as *const u32) & 0x20 != 0 {}
        ptr::write_volatile(UART as *mut u32, u32::from(value));
    }
}
fn write(s: &[u8]) { for &c in s { byte(c); } }
fn hex(n: u64) {
    write(b"0x");
    for shift in (0..16).rev() { byte(b"0123456789abcdef"[((n >> (4 * shift)) & 15) as usize]); }
}
fn line(label: &[u8], n: u64) { write(label); hex(n); byte(b'\n'); }

fn fw_select(key: u16) { unsafe { ptr::write_volatile((FW_CFG + 8) as *mut u16, key.to_be()); } }
fn fw_byte() -> u8 { unsafe { ptr::read_volatile(FW_CFG as *const u8) } }
fn fw_bytes<const N: usize>() -> [u8; N] { core::array::from_fn(|_| fw_byte()) }

fn firmware_item(filename: &[u8], size_range: core::ops::RangeInclusive<usize>) -> Option<(u16, usize)> {
    fw_select(0);
    if fw_bytes::<4>() != *b"QEMU" { return None; }
    fw_select(0x19);
    let count = u32::from_be_bytes(fw_bytes());
    if count > 256 { return None; }
    let mut found = None;
    for _ in 0..count {
        let size = u32::from_be_bytes(fw_bytes()) as usize;
        let key = u16::from_be_bytes(fw_bytes());
        let reserved = fw_bytes::<2>();
        let name = fw_bytes::<56>();
        if name.starts_with(filename) && name.get(filename.len()) == Some(&0) {
            if found.is_some() || !size_range.contains(&size)
                || !(0x20..0x4000).contains(&key) || reserved != [0; 2] { return None; }
            found = Some((key, size));
        }
    }
    found
}

// Single-CPU EL2 boot owns this immutable native ELF across both epochs.
#[cfg(not(feature = "linux-guest"))]
unsafe fn guest_file() -> Option<&'static [u8]> {
    let (key, size) = firmware_item(b"opt/org.jnox/guest-elf", 64..=MAX_ELF)?;
    fw_select(key);
    let dst = (&raw mut ELF).cast::<u8>();
    unsafe {
        for at in 0..size { dst.add(at).write(fw_byte()); }
        Some(core::slice::from_raw_parts(dst, size))
    }
}

#[unsafe(no_mangle)]
extern "C" fn hv_main() -> ! {
    let (el, ctl): (u64, u64);
    unsafe { asm!("mrs {}, CurrentEL", "mrs {}, sctlr_el2", out(reg) el, out(reg) ctl, options(nostack)); }
    if el != 8 || ctl & 5 != 0 { write(b"HOST REJECT ENTRY\n"); unsafe { hv_halt() } }
    write(b"HOST EL2 READY\n");
    #[cfg(feature = "linux-guest")]
    linux::boot();
    #[cfg(not(feature = "linux-guest"))]
    native_boot();
}

#[cfg(not(feature = "linux-guest"))]
fn native_boot() -> ! {
    let Some(image) = (unsafe { guest_file() }).and_then(image::Image::parse) else {
        write(b"HOST REJECT GUEST IMAGE\n"); unsafe { hv_halt() }
    };
    // The single boot CPU publishes this immutable image before IRQ routing.
    let image = unsafe {
        GUEST_IMAGE = Some(image);
        stage2::install();
        timer::initialize();
        (&*(&raw const GUEST_IMAGE)).as_ref().unwrap()
    };
    report_stage2();
    for epoch in [b'1', b'2'] {
        unsafe {
            image.restore();
            stage2::reset();
            LINE_START = true;
            TIMER_TICKS = 0;
        }
        write(b"HOST GUEST ENTER "); byte(epoch); byte(b'\n');
        unsafe { timer::arm(); hv_enter_guest(image.entry, 0); }
        write(b"HOST GUEST PARKED "); byte(epoch); byte(b'\n');
    }
    write(b"HOST RUNS COMPLETE\n");
    unsafe { hv_halt() }
}

fn report_stage2() {
    let (hcr, vtcr, vttbr): (u64, u64, u64);
    unsafe { asm!("mrs {}, hcr_el2","mrs {}, vtcr_el2","mrs {}, vttbr_el2",
                  out(reg) hcr, out(reg) vtcr, out(reg) vttbr, options(nostack)); }
    if hcr & 1 != 1 { write(b"HOST REJECT STAGE2\n"); unsafe { hv_halt() } }
    write(b"HOST STAGE2 ON\n");
    line(b"HOST HCR ", hcr); line(b"HOST VTCR ", vtcr); line(b"HOST VTTBR ", vttbr);
}

// UARTFR is quiescent (TX empty and RX empty). Writes to the guest's UART
// configuration registers configure no physical hardware.
fn guest_console_byte(c: u8) {
    #[cfg(feature = "control-bench")]
    control::console(c);
    // Single vCPU enters the monitor synchronously.
    unsafe {
        if LINE_START { write(b"GUEST "); }
        LINE_START = c == b'\n';
    }
    byte(c);
}

#[cfg(not(feature = "linux-guest"))]
fn uart_access(ipa: u64, esr: u64, gprs: &mut [u64; 31]) -> bool {
    let width = (esr >> 22) & 3;
    let supported_width = width == 2 || (cfg!(feature = "linux-guest") && width < 2);
    if esr & (1 << 24) == 0 || !supported_width || esr & ((1 << 10) | (1 << 8) | (1 << 7)) != 0 {
        return false;
    }
    let slot = ((esr >> 16) & 31) as usize;
    let reg = ipa.checked_sub(UART as u64);
    if esr & (1 << 6) != 0 {
        match reg {
            Some(0) => {
                let c = gprs.get(slot).copied().unwrap_or(0) as u8;
                guest_console_byte(c);
            }
            Some(0x24 | 0x28 | 0x2c | 0x30) => (),
            _ => return false,
        }
    } else if reg == Some(0x18) {
        if let Some(dst) = gprs.get_mut(slot) { *dst = 0x90; }
    } else if cfg!(feature = "linux-guest") && reg == Some(0x30) {
        // The early PL011 console saves and restores CR around polled transmission.
        if let Some(dst) = gprs.get_mut(slot) { *dst = 0x301; }
    } else { return false; }
    true
}

#[unsafe(no_mangle)]
extern "C" fn hv_guest_exception(regs: &mut [u64; 31]) -> u64 {
    let (esr, far, hpfar, pc, spsr): (u64, u64, u64, u64, u64);
    unsafe { asm!("mrs {}, esr_el2","mrs {}, far_el2","mrs {}, hpfar_el2",
        "mrs {}, elr_el2","mrs {}, spsr_el2",out(reg) esr,out(reg) far,
        out(reg) hpfar,out(reg) pc,out(reg) spsr,options(nostack)); }
    #[cfg(feature = "control-bench")]
    if control::active() {
        control::returned(regs, esr, pc, spsr);
        return 0;
    }
    let ipa = ((hpfar & 0x00ff_ffff_fff0) << 8) | (far & 4095);
    #[cfg(feature = "linux-guest")]
    if spsr & 31 == 5 && esr >> 26 == 0x16 && esr & 0xffff == 0 {
        let function = regs[0];
        return match linux::devices::hvc(regs) {
            linux::devices::Hvc::Resume => 0,
            linux::devices::Hvc::PowerOff => {
                line(b"HOST PSCI FUNCTION ", function);
                line(b"HOST PSCI ELR ", pc);
                line(b"HOST PSCI SPSR ", spsr);
                1
            }
        };
    }
    if spsr & 31 == 5 && esr >> 26 == 0x24 && (esr & 0x3c) == 4 {
        #[cfg(feature = "linux-guest")]
        let handled = if linux::devices::uart(ipa, esr, regs) {
            linux::vgic::uart_level();
            true
        } else {
            linux::vgic::distributor(ipa, esr, regs)
        };
        #[cfg(not(feature = "linux-guest"))]
        let handled = uart_access(ipa, esr, regs);
        if handled {
            unsafe { asm!("msr elr_el2, {}",in(reg) pc+4, options(nostack)); }
            return 0;
        }
    }
    write(b"HOST UNHANDLED GUEST TRAP\n");
    line(b"HOST ESR ",esr); line(b"HOST FAR ",far); line(b"HOST IPA ",ipa); line(b"HOST ELR ",pc);
    line(b"HOST SPSR ",spsr);
    unsafe { hv_halt() }
}

#[unsafe(no_mangle)]
#[cfg(not(feature = "linux-guest"))]
extern "C" fn hv_guest_irq() -> u64 {
    let (pc, spsr): (usize, u64);
    unsafe {
        asm!("mrs {}, elr_el2", "mrs {}, spsr_el2", out(reg) pc, out(reg) spsr,
            options(nostack));
        let id = timer::acknowledge();
        if id != timer::INTID {
            line(b"HOST UNEXPECTED INTID ", u64::from(id));
            hv_halt();
        }
        TIMER_TICKS += 1;
        let image = (&*(&raw const GUEST_IMAGE)).as_ref().unwrap();
        if spsr & 31 == 5 && timer::at_park(image, pc) {
            line(b"HOST TIMER INTID ", u64::from(id));
            line(b"HOST TIMER ELR ", pc as u64);
            line(b"HOST TIMER SPSR ", spsr);
            return 1;
        }
        if TIMER_TICKS >= timer::MAX_TICKS {
            line(b"HOST GUEST TIMEOUT ELR ", pc as u64);
            hv_halt();
        }
        timer::arm();
    }
    0
}

#[cfg(feature = "linux-guest")]
#[unsafe(no_mangle)]
extern "C" fn hv_guest_irq(regs: &mut [u64; 31]) -> u64 {
    linux::vgic::physical_irq(regs);
    0
}

#[unsafe(no_mangle)]
extern "C" fn hv_host_fault() -> ! {
    let (esr, far, pc): (u64, u64, u64);
    unsafe { asm!("mrs {}, esr_el2","mrs {}, far_el2","mrs {}, elr_el2",
                  out(reg) esr,out(reg) far,out(reg) pc,options(nostack)); }
    write(b"HOST UNHANDLED EXCEPTION\n");
    line(b"HOST ESR ",esr); line(b"HOST FAR ",far); line(b"HOST ELR ",pc);
    unsafe { hv_halt() }
}

#[panic_handler]
fn panic(_: &PanicInfo) -> ! { write(b"HOST PANIC\n"); unsafe { hv_halt() } }
