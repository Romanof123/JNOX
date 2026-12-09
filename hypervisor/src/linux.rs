//! Direct arm64 Image boot for the one-CPU Linux early-console profile.
use core::{arch::asm, ptr, slice};
use crate::{firmware_item, fw_byte, fw_bytes, fw_select, hv_enter_guest, hv_halt, line,
            report_stage2, stage2, write};

mod fdt;
pub(super) mod devices;
pub(super) mod vgic;

const IMAGE_BASE: usize = 0x4020_0000;
const DTB: usize = 0x47e0_0000;
const INITRD: usize = 0x4800_0000;
const MIB: usize = 1024 * 1024;

#[derive(Clone, Copy)]
struct File {
    selector: u16,
    size: usize,
}

impl File {
    fn lookup(name: &[u8], min: usize, max: usize) -> Option<Self> {
        let (selector, size) = firmware_item(name, min..=max)?;
        Some(Self { selector, size })
    }

    // These ranges are validated as disjoint and inside guest-owned RAM by
    // Layout::read. Firmware input stays in the host-owned fw_cfg device.
    unsafe fn load(self, ipa: usize) {
        fw_select(self.selector);
        let destination = backing(ipa) as *mut u8;
        for index in 0..self.size {
            unsafe { destination.add(index).write(fw_byte()) }
        }
    }
}

fn backing(ipa: usize) -> usize {
    stage2::RAM_PA + (ipa - stage2::IPA_START)
}

struct Layout {
    image: File,
    initrd: File,
    dtb: File,
    entry: usize,
}

impl Layout {
    fn read() -> Option<Self> {
        let image = File::lookup(b"opt/org.jnox/linux-image", 64, 64 * MIB)?;
        let dtb = File::lookup(b"opt/org.jnox/linux-dtb", 40, 2 * MIB)?;
        let initrd = File::lookup(b"opt/org.jnox/linux-initrd", 110, 64 * MIB)?;
        if image.selector == dtb.selector || image.selector == initrd.selector
            || dtb.selector == initrd.selector { return None; }

        fw_select(image.selector);
        let header = fw_bytes::<64>();
        let text_offset = usize::try_from(u64::from_le_bytes(header[8..16].try_into().ok()?)).ok()?;
        let image_size = usize::try_from(u64::from_le_bytes(header[16..24].try_into().ok()?)).ok()?;
        let flags = u64::from_le_bytes(header[24..32].try_into().ok()?);
        // The first profile is little-endian, 4-KiB-pages, relocatable-placement.
        if &header[56..60] != b"ARM\x64" || flags != 0x0a || image_size == 0 { return None; }
        let entry = IMAGE_BASE.checked_add(text_offset)?;
        if entry & 3 != 0 || entry.checked_add(image_size.max(image.size))? > DTB
            || DTB.checked_add(dtb.size)? > INITRD
            || INITRD.checked_add(initrd.size)? > stage2::IPA_START + stage2::RAM_BYTES {
            return None;
        }
        Some(Self { image, initrd, dtb, entry })
    }
}

fn rejected(reason: &[u8]) -> ! {
    write(b"HOST REJECT LINUX ");
    write(reason);
    write(b"\n");
    unsafe { hv_halt() }
}

pub fn boot() -> ! {
    let layout = Layout::read().unwrap_or_else(|| rejected(b"LAYOUT"));
    unsafe {
        ptr::write_bytes(stage2::RAM_PA as *mut u8, 0, stage2::RAM_BYTES);
        layout.dtb.load(DTB);
        let dtb = slice::from_raw_parts(backing(DTB) as *const u8, layout.dtb.size);
        if !fdt::matches_profile(dtb, INITRD, layout.initrd.size) { rejected(b"DTB") }
        layout.image.load(layout.entry);
        layout.initrd.load(INITRD);
        stage2::install();
        devices::reset();
        vgic::initialize();
        // EL2 boot rejected an enabled data cache. Publish RAM writes to PoC
        // and invalidate any stale instructions before Linux enables stage 1.
        let midr: u64;
        let mpidr: u64;
        asm!("mrs {}, midr_el1", "mrs {}, mpidr_el1",
             out(reg) midr, out(reg) mpidr, options(nostack));
        asm!("msr vpidr_el2, {}", "msr vmpidr_el2, {}", "dsb sy", "ic iallu",
             "dsb sy", "isb", in(reg) midr, in(reg) mpidr, options(nostack));
    }
    #[cfg(feature = "control-bench")]
    crate::control::init();
    report_stage2();
    line(b"HOST LINUX ENTRY ", layout.entry as u64);
    line(b"HOST LINUX DTB ", DTB as u64);
    line(b"HOST LINUX INITRD ", INITRD as u64);
    line(b"HOST LINUX IMAGE BYTES ", layout.image.size as u64);
    line(b"HOST LINUX DTB BYTES ", layout.dtb.size as u64);
    line(b"HOST LINUX INITRD BYTES ", layout.initrd.size as u64);
    write(b"HOST LINUX EL1 ENTER\n");
    unsafe { hv_enter_guest(layout.entry, DTB) };
    vgic::finish();
    write(b"HOST LINUX POWERED OFF\n");
    unsafe { hv_halt() }
}
