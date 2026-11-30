//! Guest-owned PL011 console and PSCI calls for one AArch64 Linux vCPU.
use core::sync::atomic::{AtomicU32, Ordering::Relaxed};

const UART_BASE: u64 = 0x0900_0000;
const TX_IRQ: u32 = 1 << 5;
const UART_ENABLE: u32 = 1;
const TX_ENABLE: u32 = 1 << 8;
const BOOT_CONTROL: u32 = UART_ENABLE | TX_ENABLE | (1 << 9);

// The firmware handoff leaves a 24 MHz, 115200-baud 8N1 console ready.
static INTEGER_DIVISOR: AtomicU32 = AtomicU32::new(13);
static FRACTIONAL_DIVISOR: AtomicU32 = AtomicU32::new(1);
static LINE_CONTROL: AtomicU32 = AtomicU32::new(0x70);
static CONTROL: AtomicU32 = AtomicU32::new(BOOT_CONTROL);
static FIFO_LEVELS: AtomicU32 = AtomicU32::new(0x12);
static INTERRUPT_MASK: AtomicU32 = AtomicU32::new(0);
static RAW_INTERRUPT: AtomicU32 = AtomicU32::new(0);

pub fn reset() {
    INTEGER_DIVISOR.store(13, Relaxed);
    FRACTIONAL_DIVISOR.store(1, Relaxed);
    LINE_CONTROL.store(0x70, Relaxed);
    CONTROL.store(BOOT_CONTROL, Relaxed);
    FIFO_LEVELS.store(0x12, Relaxed);
    INTERRUPT_MASK.store(0, Relaxed);
    RAW_INTERRUPT.store(0, Relaxed);
}

// Guest PL011 UARTINTR is wired to guest INTID 33. The transmitter drains
// synchronously and latches TX on transmission. The input FIFO stays empty.
pub fn tx_irq_asserted() -> bool {
    RAW_INTERRUPT.load(Relaxed) & INTERRUPT_MASK.load(Relaxed) & TX_IRQ != 0
}

fn config_register(offset: u64) -> Option<(&'static AtomicU32, u32)> {
    Some(match offset {
        0x24 => (&INTEGER_DIVISOR, 0xffff),
        0x28 => (&FRACTIONAL_DIVISOR, 0x3f),
        0x2c => (&LINE_CONTROL, 0xff),
        0x30 => (&CONTROL, 0xff87),
        0x34 => (&FIFO_LEVELS, 0x3f),
        0x38 => (&INTERRUPT_MASK, 0x7ff),
        _ => return None,
    })
}

fn uart_read(offset: u64) -> Option<u32> {
    if let Some((register, _)) = config_register(offset) {
        return Some(register.load(Relaxed));
    }
    Some(match offset {
        0x00 | 0x04 | 0x48 => 0, // empty RX, no errors, no DMA
        0x18 => 0x90,             // TXFE and RXFE
        0x3c => RAW_INTERRUPT.load(Relaxed),
        0x40 => RAW_INTERRUPT.load(Relaxed) & INTERRUPT_MASK.load(Relaxed),
        // PrimeCell peripheral ID 0x00141011 and component ID 0xb105f00d.
        0xfe0..=0xffc => {
            const ID_BYTES: [u8; 8] = [0x11, 0x10, 0x14, 0x00, 0x0d, 0xf0, 0x05, 0xb1];
            u32::from(ID_BYTES[((offset - 0xfe0) / 4) as usize])
        }
        _ => return None,
    })
}

fn uart_write(offset: u64, value: u32) -> bool {
    if let Some((register, mask)) = config_register(offset) {
        register.store(value & mask, Relaxed);
        return true;
    }
    match offset {
        0x00 => {
            let enabled = UART_ENABLE | TX_ENABLE;
            if CONTROL.load(Relaxed) & enabled == enabled {
                crate::guest_console_byte(value as u8);
                RAW_INTERRUPT.store(TX_IRQ, Relaxed);
            }
        }
        0x04 => {} // error clear; the guest has no RX source
        0x44 => { RAW_INTERRUPT.fetch_and(!value, Relaxed); }
        0x48 => {} // no DMA channel
        _ => return false,
    }
    true
}

// The dispatcher checks the exception class and Stage-2 fault status. Only
// scalar byte, halfword and word accesses to defined register bases are used.
pub fn uart(ipa: u64, esr: u64, regs: &mut [u64; 31]) -> bool {
    let Some(offset) = ipa.checked_sub(UART_BASE) else { return false };
    let sas = (esr >> 22) & 3;
    let invalid = (1 << 10) | (1 << 8) | (1 << 7); // FnV, CM, S1PTW
    if esr & (1 << 24) == 0 || esr & invalid != 0 || sas > 2 || offset >= 4096 || offset & 3 != 0 {
        return false;
    }
    let bits = 8u32 << sas;
    let mask = u64::MAX >> (64 - bits);
    let reg = ((esr >> 16) & 31) as usize;
    if esr & (1 << 6) != 0 {
        let value = regs.get(reg).copied().unwrap_or(0); // XZR/WZR
        return uart_write(offset, (value & mask) as u32);
    }
    let Some(value) = uart_read(offset) else { return false };
    if let Some(destination) = regs.get_mut(reg) {
        let mut value = u64::from(value) & mask;
        if esr & (1 << 21) != 0 && value & (1 << (bits - 1)) != 0 {
            value |= !mask; // SSE extends the memory operand to the destination size.
        }
        if esr & (1 << 15) == 0 { value &= u64::from(u32::MAX); } // W register write
        *destination = value;
    }
    true
}

pub enum Hvc {
    Resume,
    PowerOff,
}

const SMCCC_VERSION: u32 = 0x8000_0000;
const PSCI_VERSION: u32 = 0x8400_0000;
const AFFINITY_INFO32: u32 = 0x8400_0004;
const AFFINITY_INFO64: u32 = 0xc400_0004;
const SYSTEM_OFF: u32 = 0x8400_0008;
const PSCI_FEATURES: u32 = 0x8400_000a;
const NOT_SUPPORTED: u64 = (-1i64) as u64;
const INVALID_PARAMETERS: u64 = (-2i64) as u64;

// The caller accepts HVC #0 from guest EL1. Every returning call changes x0
// only. SYSTEM_OFF hands control to the host's guest lifecycle handler.
pub fn hvc(regs: &mut [u64; 31]) -> Hvc {
    let function = regs[0] as u32;
    regs[0] = match function {
        PSCI_VERSION => 0x0001_0000,
        SMCCC_VERSION => 0x0001_0001,
        PSCI_FEATURES => match regs[1] as u32 {
            PSCI_VERSION | SMCCC_VERSION | AFFINITY_INFO32 | AFFINITY_INFO64 | SYSTEM_OFF | PSCI_FEATURES => 0,
            _ => NOT_SUPPORTED,
        },
        AFFINITY_INFO32 | AFFINITY_INFO64 => {
            // The device tree publishes just cpu@0. SMC32 arguments occupy W registers.
            let mask = if function == AFFINITY_INFO32 { u64::from(u32::MAX) } else { u64::MAX };
            if regs[1] & mask == 0 && regs[2] & mask <= 3 { 0 } else { INVALID_PARAMETERS }
        }
        SYSTEM_OFF => return Hvc::PowerOff,
        _ => NOT_SUPPORTED,
    };
    Hvc::Resume
}
