use core::{arch::asm, ptr};

pub const IPA_START: usize = 0x4000_0000;
#[cfg(not(feature = "linux-guest"))]
pub const RAM_PA: usize = 0x4800_0000;
#[cfg(not(feature = "linux-guest"))]
pub const RAM_BYTES: usize = 64 * 1024 * 1024;
#[cfg(feature = "linux-guest")]
pub const RAM_PA: usize = 0x5000_0000;
#[cfg(feature = "linux-guest")]
pub const RAM_BYTES: usize = 256 * 1024 * 1024;
const BLOCK: usize = 2 * 1024 * 1024;
const AF: u64 = 1 << 10;
const INNER: u64 = 3 << 8;
const RW: u64 = 3 << 6;
const NORMAL_WB: u64 = 15 << 2;
const XN: u64 = 1 << 54;

#[repr(C, align(4096))]
struct Table([u64; 512]);
#[repr(C, align(4096))]
struct Page([u8; 4096]);

#[unsafe(no_mangle)] static mut HV_STAGE2_ROOT: Table = Table([0; 512]);
static mut LOW: Table = Table([0; 512]);
static mut RAM: Table = Table([0; 512]);
static mut GIC: Table = Table([0; 512]);
// No real interrupt distributor, device or DMA master is assigned. The
// masked-IRQ native test initializes a pair of private GIC register pages.
#[unsafe(no_mangle)] static mut HV_GICD_SHADOW: Page = Page([0; 4096]);
#[unsafe(no_mangle)] static mut HV_GICC_SHADOW: Page = Page([0; 4096]);

pub unsafe fn install() {
    unsafe {
        (*(&raw mut HV_STAGE2_ROOT)).0[0] = (&raw const LOW) as u64 | 3;
        (*(&raw mut LOW)).0[0x0800_0000 / BLOCK] = (&raw const GIC) as u64 | 3;
        #[cfg(not(feature = "linux-guest"))]
        {
            (*(&raw mut GIC)).0[0] = (&raw const HV_GICD_SHADOW) as u64 | AF | RW | XN | 3;
            (*(&raw mut GIC)).0[16] = (&raw const HV_GICC_SHADOW) as u64 | AF | RW | XN | 3;
        }
        #[cfg(feature = "linux-guest")]
        {
            // Expose only the virtual CPU interface (including GICV_DIR).
            // The real distributor, physical CPU and hypervisor interface stay private.
            (*(&raw mut GIC)).0[16] = 0x0804_0000 | AF | RW | XN | 3;
            (*(&raw mut GIC)).0[17] = 0x0804_1000 | AF | RW | XN | 3;
        }
        (*(&raw mut HV_STAGE2_ROOT)).0[1] = (&raw const RAM) as u64 | 3;
        for n in 0..RAM_BYTES / BLOCK {
            (*(&raw mut RAM)).0[n] = (RAM_PA + n * BLOCK) as u64 | AF | INNER | RW | NORMAL_WB | 1;
        }
        // VTCR: required RES1, 40-bit PA, 4K granule, inner-shareable WBWA
        // walks, start level 1 and 39-bit IPA. VMID 1 uses this one table.
        let vtcr = (1u64 << 31) | (2 << 16) | (3 << 12) | (1 << 10) | (1 << 8) | (1 << 6) | 25;
        let vttbr = (1u64 << 48) | (&raw const HV_STAGE2_ROOT) as u64;
        // AArch64 EL1, route physical IRQ/FIQ/SError to EL2, stage 2 on.
        let hcr = (1u64 << 31) | (7 << 3) | 1;
        asm!("dsb sy", "msr vtcr_el2, {v}", "msr vttbr_el2, {b}", "isb",
             "tlbi vmalls12e1is", "dsb ish", "isb", "msr cnthctl_el2, {timers}",
             "msr hcr_el2, {h}", "isb", v=in(reg) vtcr, b=in(reg) vttbr,
             timers=in(reg) 3u64, h=in(reg) hcr, options(nostack));
    }
}

pub unsafe fn reset() {
    unsafe {
        ptr::write_bytes((&raw mut HV_GICD_SHADOW).cast::<u8>(), 0, 4096);
        ptr::write_bytes((&raw mut HV_GICC_SHADOW).cast::<u8>(), 0, 4096);
        // Guest RAM may have new page tables and executable bytes at identical IPAs.
        asm!("dsb sy", "tlbi vmalls12e1is", "ic iallu", "dsb sy", "isb", options(nostack));
    }
}
