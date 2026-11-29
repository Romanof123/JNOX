//! Diagnostic-package markers for the first physical press. No client data is printed.
use core::sync::atomic::{AtomicBool, Ordering};

pub fn line(bytes: &[u8]) {
    extern "C" { fn write(fd: i32, buf: *const u8, size: usize) -> isize; }
    unsafe { write(2, bytes.as_ptr(), bytes.len()); }
}

pub fn bindings(count: usize) {
    let mut bytes = *b"JNOX INPUT BINDINGS 00\n";
    let digits = bytes.len() - 3;
    bytes[digits] += (count / 10) as u8;
    bytes[digits + 1] += (count % 10) as u8;
    line(&bytes);
}

pub fn xwl_enter(surface: &crate::surface::Surface) {
    static REPORTED: AtomicBool = AtomicBool::new(false);
    if surface.mapped && &surface.app_id[..surface.app_len] == b"org.freedesktop.Xwayland"
        && !REPORTED.swap(true, Ordering::Relaxed) {
        line(b"JNOX INPUT XWL_ENTER_QUEUED\n");
    }
}

pub fn cursor_ack() {
    static REPORTED: AtomicBool = AtomicBool::new(false);
    if !REPORTED.swap(true, Ordering::Relaxed) { line(b"JNOX INPUT XWL_CURSOR_ACK\n"); }
}
