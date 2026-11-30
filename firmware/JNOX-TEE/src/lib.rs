#![no_std]

/// AAPCS64 returns this pair in x0 and x1. The return stub supplies the two reserved zeros.
#[derive(Debug, PartialEq, Eq)]
#[repr(C)]
pub struct VersionReply {
    pub status: i64,
    pub major: u64,
}

/// The assembly entry has checked x0. All seven reserved registers retain their full width.
#[no_mangle]
pub extern "C" fn tee_version(
    _function: u64, x1: u64, x2: u64, x3: u64, x4: u64, x5: u64, x6: u64, x7: u64,
) -> VersionReply {
    if (x1 | x2 | x3 | x4 | x5 | x6 | x7) == 0 {
        VersionReply { status: 0, major: 1 }
    } else {
        VersionReply { status: -2, major: 0 }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn request([a, b, c, d, e, f, g]: [u64; 7]) -> VersionReply {
        tee_version(0xc3004a00, a, b, c, d, e, f, g)
    }

    #[test]
    fn zero_reserved_registers_return_version_one() {
        assert_eq!(request([0; 7]), VersionReply { status: 0, major: 1 });
    }

    #[test]
    fn each_bit_of_each_reserved_register_rejects() {
        for register in 0..7 {
            for bit in 0..64 {
                let mut args = [0; 7];
                args[register] = 1 << bit;
                assert_eq!(request(args), VersionReply { status: -2, major: 0 });
            }
        }
        assert_eq!(request([u64::MAX; 7]), VersionReply { status: -2, major: 0 });
    }
}
