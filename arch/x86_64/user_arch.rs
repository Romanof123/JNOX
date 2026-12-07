//! Single-vCPU ring-3 address spaces and privilege-transition stacks.
//! The linker's 2 MiB limit keeps all backing pages reachable by identity in ring 0.
use core::arch::{asm, x86_64::__cpuid};
use core::mem::{offset_of, size_of};

pub const USER_CODE: usize = 0x400000;
pub const USER_DATA: usize = USER_CODE + 4096;
pub const USER_STACK_TOP: usize = USER_DATA + 4096;
pub const USER_SS: usize = 0x1b;
pub const USER_CS: usize = 0x23;

const PRESENT: u64 = 1;
const WRITE: u64 = 1 << 1;
const USER: u64 = 1 << 2;
const LARGE: u64 = 1 << 7;
const NO_EXECUTE: u64 = 1 << 63;
const TABLE_FLAGS: u64 = PRESENT | WRITE | USER;

#[repr(C, align(4096))]
struct Space {
    root: [u64; 512],
    pdpt: [u64; 512],
    pd: [u64; 512],
    pt: [u64; 512],
    code: [u8; 4096],
    data: [u8; 4096],
}

static mut SPACES: [Space; 2] = [const {
    Space { root: [0; 512], pdpt: [0; 512], pd: [0; 512], pt: [0; 512],
            code: [0; 4096], data: [0; 4096] }
}; 2];

#[repr(C, packed)]
struct Tss {
    reserved0: u32,
    rsp: [u64; 3],
    reserved1: u64,
    ist: [u64; 7],
    reserved2: u64,
    reserved3: u16,
    io_map_base: u16,
}

const _: () = assert!(size_of::<Tss>() == 104 && offset_of!(Tss, rsp) == 4
                       && offset_of!(Tss, io_map_base) == 102);
static mut TSS: Tss = Tss {
    reserved0: 0, rsp: [0; 3], reserved1: 0, ist: [0; 7], reserved2: 0, reserved3: 0,
    // The bitmap begins outside the segment limit, denying CPL3 port access at IOPL 0.
    io_map_base: size_of::<Tss>() as u16,
};

// Preserve the boot CS/SS descriptors; append user SS/CS and the two-slot 64-bit TSS.
static mut GDT: [u64; 7] = [
    0, 0x00af_9a00_0000_ffff, 0x00cf_9200_0000_ffff,
    0x00cf_f200_0000_ffff, 0x00af_fa00_0000_ffff, 0, 0,
];

#[repr(C, packed)]
struct Gdtr {
    limit: u16,
    base: u64,
}

fn space(id: usize) -> *mut Space {
    assert!(id < 2);
    unsafe { (&raw mut SPACES).cast::<Space>().add(id) }
}

pub fn root_pa(id: usize) -> usize {
    space(id) as usize
}

#[cfg(not(x86_supervision))]
pub fn data_pa(id: usize) -> usize {
    unsafe { (&raw const (*space(id)).data) as usize }
}

pub fn active_root() -> usize {
    let value;
    unsafe { asm!("mov {}, cr3", out(reg) value, options(nomem, nostack, preserves_flags)) };
    value
}

pub fn rsp0() -> usize {
    unsafe { (&raw const TSS.rsp).cast::<u64>().read_unaligned() as usize }
}

/// Called once at boot, at CPL0 on the bootstrap mapping with interrupts disabled.
#[cfg(not(x86_native_apps))]
pub unsafe fn prepare(images: [&[u8]; 2]) {
    assert!(images.iter().all(|image| !image.is_empty() && image.len() <= 4096));
    unsafe {
        initialize();
        for (id, image) in images.into_iter().enumerate() {
            let s = &mut *space(id);
            s.code[..image.len()].copy_from_slice(image);
            map_user_pages(s);
        }
    }
}

fn map_user_pages(s: &mut Space) {
    s.pt[0] = s.code.as_ptr() as u64 | USER | PRESENT;
    s.pt[1] = s.data.as_ptr() as u64 | USER | WRITE | PRESENT | NO_EXECUTE;
}

/// The caller owns the bootstrap CPU and executes on the supervisor mapping.
pub unsafe fn initialize() {
    unsafe {
        // The boot shim already checked for CPUID leaf 0x80000001.
        assert_ne!(__cpuid(0x80000001).edx & (1 << 20), 0, "NX required");
        let (low, high): (u32, u32);
        asm!("rdmsr", in("ecx") 0xc000_0080u32, out("eax") low, out("edx") high,
             options(nostack, preserves_flags));
        asm!("wrmsr", in("ecx") 0xc000_0080u32, in("eax") low | (1 << 11), in("edx") high,
             options(nostack, preserves_flags));
        for id in 0..2 {
            let s = &mut *space(id);
            s.root[0] = s.pdpt.as_ptr() as u64 | TABLE_FLAGS;
            #[cfg(x86_supervision)]
            {
                unsafe extern "C" { static hpet_directory: u8; }
                s.pdpt[1] = (&raw const hpet_directory) as u64 | WRITE | PRESENT;
            }
            s.pdpt[0] = s.pd.as_ptr() as u64 | TABLE_FLAGS;
            s.pd[0] = LARGE | WRITE | PRESENT; // No user access to the physical identity alias.
            s.pd[USER_CODE >> 21] = s.pt.as_ptr() as u64 | TABLE_FLAGS;
        }
        let base = (&raw const TSS) as u64;
        let limit = (size_of::<Tss>() - 1) as u64;
        GDT[5] = limit | ((base & 0xff_ffff) << 16) | (0x89 << 40) | ((base & 0xff00_0000) << 32);
        GDT[6] = base >> 32;
        let gdtr = Gdtr { limit: (size_of::<[u64; 7]>() - 1) as u16, base: (&raw const GDT) as u64 };
        asm!("lgdt [{}]", in(reg) &gdtr, options(nostack, preserves_flags));
        asm!("ltr {0:x}", in(reg) 0x28u16, options(nostack, preserves_flags));
        let cr0: usize;
        asm!("mov {}, cr0", out(reg) cr0, options(nomem, nostack, preserves_flags));
        asm!("mov cr0, {}", in(reg) cr0 | (1 << 16), options(nostack, preserves_flags));
    }
}

#[cfg(x86_native_apps)]
pub unsafe fn load_app(id: usize, bytes: &[u8], name: &[u8], round: u8) -> Result<(usize, usize), crate::native_elf::Error> {
    // Upper half of the data page is reserved by the loader for argv and stack.
    const ARGV: usize = crate::native_elf::DATA_LIMIT;
    const _: () = assert!(USER_CODE == crate::native_elf::CODE_BASE && USER_DATA == crate::native_elf::DATA_BASE);
    const NAME: usize = ARGV + 3 * size_of::<usize>();
    let last_argument = if cfg!(x86_supervision) { 4 } else { 2 };
    assert!(name.len() <= 16 && (1..=last_argument).contains(&round));
    let s = unsafe { &mut *space(id) };
    assert_eq!(&s.pt[..2], &[0, 0]);
    let entry = crate::native_elf::load(bytes, &mut s.code, &mut s.data)?;
    let arg = NAME + name.len() + 1;
    s.data[NAME..NAME + name.len()].copy_from_slice(name);
    s.data[arg] = b'0' + round;
    for (i, pointer) in [USER_DATA + NAME, USER_DATA + arg, 0].into_iter().enumerate() {
        let start = ARGV + i * size_of::<usize>();
        s.data[start..start + 8].copy_from_slice(&pointer.to_le_bytes());
    }
    map_user_pages(s);
    Ok((entry, USER_DATA + ARGV))
}

#[cfg(x86_native_apps)]
pub unsafe fn release_app(id: usize) {
    assert_ne!(active_root(), root_pa(id));
    let s = unsafe { &mut *space(id) };
    s.pt[..2].fill(0);
    s.code.fill(0);
    s.data.fill(0);
    // No PCIDs or global user mappings. Reloading CR3 flushes this slot's TLB.
    assert!(s.code.iter().chain(&s.data).all(|&byte| byte == 0));
}

/// Restore a known supervisor page table before detaching the current user's pages.
#[cfg(x86_supervision)]
pub unsafe fn switch_root(root: usize) {
    unsafe { asm!("mov cr3, {}", in(reg) root, options(nostack, preserves_flags)) };
}

/// Select one already prepared space and its kernel stack before returning to its user frame.
/// Must run at CPL0 with interrupts disabled.
pub unsafe fn activate(id: usize, kernel_stack_top: usize) {
    assert!(kernel_stack_top > 0 && kernel_stack_top <= 0x200000 && kernel_stack_top % 16 == 0);
    let root = root_pa(id);
    unsafe {
        (&raw mut TSS.rsp).cast::<u64>().write_unaligned(kernel_stack_top as u64);
        asm!("mov cr3, {}", in(reg) root, options(nostack, preserves_flags));
    }
}
