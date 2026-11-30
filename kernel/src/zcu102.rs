//! CPU0 peripherals of QEMU's Xilinx Zynq UltraScale+ MPSoC model.
use core::ptr;

pub(crate) const UART0: usize = 0xff00_0000;
#[cfg(jnox_task_policy)]
pub(crate) const GICD: usize = 0xf901_0000;
#[cfg(jnox_task_policy)]
pub(crate) const GICC: usize = 0xf902_0000;

pub(super) fn uart_init() {
    // Cold boot owns the Cadence UART. Disable interrupts, reset TX/RX,
    // then select 8N1, normal mode, ~115200 baud from QEMU's 50 MHz clock.
    unsafe {
        ptr::write_volatile((UART0 + 0x0c) as *mut u32, u32::MAX);
        ptr::write_volatile(UART0 as *mut u32, 0x28);
        ptr::write_volatile(UART0 as *mut u32, 0x03);
        ptr::write_volatile((UART0 + 0x18) as *mut u32, 62);
        ptr::write_volatile((UART0 + 0x34) as *mut u32, 6);
        // QEMU 6.2 applies the divisors to the serial backend on a mode write.
        ptr::write_volatile((UART0 + 0x04) as *mut u32, 0x20);
        ptr::write_volatile(UART0 as *mut u32, 0x14);
    }
}

pub(super) fn uart_write(bytes: &[u8]) {
    for &byte in bytes {
        // TXFULL in Channel Status gates each 32-bit write to the TX FIFO.
        unsafe {
            while ptr::read_volatile((UART0 + 0x2c) as *const u32) & (1 << 4) != 0 {
                core::hint::spin_loop();
            }
            ptr::write_volatile((UART0 + 0x30) as *mut u32, u32::from(byte));
        }
    }
}
