const VERSION: u64 = 0xc300_4a00;
const UNKNOWN: u64 = 0xc300_4aff;
const SUPPORTED: [u64; 4] = [0, 1, 0, 0];

#[cfg(all(feature = "tee-media-bench", feature = "tee-storage-bench"))]
compile_error!("select either tee-media-bench or tee-storage-bench for a standalone TEE boot");

#[cfg(all(feature = "tee-storage-bench", not(test)))]
#[path = "tee_storage_bench.rs"]
mod storage;

fn probe(diagnostic: bool, mut query: impl FnMut(&str, u64, u64) -> [u64; 4]) -> bool {
    let supported = query("version", VERSION, 0) == SUPPORTED;
    if diagnostic {
        // Run all cases, including the final valid call, even after a mismatch.
        let unsupported = query("unknown", UNKNOWN, 0) == [(-1_i64) as u64, 0, 0, 0];
        let invalid = query("reserved", VERSION, 1) == [(-2_i64) as u64, 0, 0, 0];
        let recovered = query("version", VERSION, 0) == SUPPORTED;
        return supported && unsupported && invalid && recovered;
    }
    supported
}

#[cfg(not(test))]
pub(super) fn boot() {
    use core::fmt::{self, Write};
    use core::sync::atomic::{AtomicBool, Ordering};
    use crate::{arch::tee, uart_write};

    static VERSION_AVAILABLE: AtomicBool = AtomicBool::new(false);
    struct Uart;
    impl Write for Uart {
        fn write_str(&mut self, value: &str) -> fmt::Result {
            uart_write(value.as_bytes());
            Ok(())
        }
    }

    let available = probe(cfg!(feature = "tee-probe-diagnostic"), |case, function, reserved| {
        let reply = tee::call(function, reserved);
        let [status, major, minor, extra] = reply;
        let _ = writeln!(Uart, "JNOX TEE {case} ({},{major},{minor},{extra})", status as i64);
        reply
    });
    VERSION_AVAILABLE.store(available, Ordering::Relaxed);
    if VERSION_AVAILABLE.load(Ordering::Relaxed) {
        uart_write(b"JNOX TEE GATE SUPPORTED\n");
        #[cfg(feature = "tee-storage-bench")]
        storage::boot();
        #[cfg(feature = "tee-media-bench")]
        crate::tee_media_bench::boot();
    } else {
        uart_write(b"JNOX TEE GATE DISABLED\n");
        #[cfg(feature = "tee-storage-bench")]
        uart_write(b"JNOX TEE STORAGE FAIL case=version\n");
        #[cfg(feature = "tee-media-bench")]
        uart_write(b"JNOX TEE MEDIA FAIL case=version\n");
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ordinary_boot_probes_once_and_requires_the_exact_tuple() {
        for reply in [
            SUPPORTED, [u64::MAX, 0, 0, 0], [u64::MAX - 1, 0, 0, 0],
            [0, 2, 0, 0], [0, 1, 1, 0], [0, 1, 0, 1], [1 << 32, 1, 0, 0],
        ] {
            let mut calls = 0;
            let available = probe(false, |_, function, reserved| {
                assert_eq!((function, reserved), (VERSION, 0));
                calls += 1;
                reply
            });
            assert_eq!(calls, 1);
            assert_eq!(available, reply == SUPPORTED);
        }
    }

    #[test]
    fn diagnostic_finishes_every_case_and_disables_on_any_mismatch() {
        let cases = [
            (VERSION, 0, SUPPORTED), (UNKNOWN, 0, [u64::MAX, 0, 0, 0]),
            (VERSION, 1, [u64::MAX - 1, 0, 0, 0]), (VERSION, 0, SUPPORTED),
        ];
        for mismatch in 0..=cases.len() {
            let mut index = 0;
            let available = probe(true, |_, function, reserved| {
                let (expected_function, expected_reserved, mut result) = cases[index];
                assert_eq!((function, reserved), (expected_function, expected_reserved));
                if index == mismatch {
                    result[3] = 1;
                }
                index += 1;
                result
            });
            assert_eq!(index, cases.len());
            assert_eq!(available, mismatch == cases.len());
        }
    }
}
