#![no_std]
#![forbid(unsafe_code)]

pub const VERSION: u64 = 0xc300_4a00;
pub const COMPLETE: u64 = 0xc300_4a01;

/// This single-owner firmware has one dispatchable NS call.
pub fn accepts_request(fid: u64) -> bool {
    fid == VERSION
}

/// EL3 calls this only for SMC #0 from the fixed completion PC during an
/// active transaction. The secure frame supplies x0..x4, the NS frame x0..x7.
pub fn accepts_completion(request: &[u64; 8], reply: &[u64; 5]) -> bool {
    if !accepts_request(request[0]) || reply[0] != COMPLETE {
        return false;
    }
    let expected = if request[1..].iter().all(|&arg| arg == 0) {
        [0, 1, 0, 0]
    } else {
        [(-2i64) as u64, 0, 0, 0]
    };
    reply[1..] == expected
}

#[cfg(test)]
mod tests {
    use super::*;
    const OK: [u64; 5] = [COMPLETE, 0, 1, 0, 0];
    const BAD_ARG: [u64; 5] = [COMPLETE, u64::MAX - 1, 0, 0, 0];

    #[test]
    fn only_the_complete_version_fid_enters_the_payload() {
        assert!(accepts_request(VERSION));
        for fid in [
            0xc3004aff,
            COMPLETE,
            0x84000000,
            0x43004a00,
            VERSION | 1 << 32,
        ] {
            assert!(!accepts_request(fid));
        }
    }

    #[test]
    fn each_reserved_argument_selects_exactly_one_public_reply() {
        let mut request = [0; 8];
        request[0] = VERSION;
        assert!(accepts_completion(&request, &OK));
        assert!(!accepts_completion(&request, &BAD_ARG));
        for index in 1..8 {
            let mut invalid = request;
            invalid[index] = 1 << 63;
            assert!(accepts_completion(&invalid, &BAD_ARG));
            assert!(!accepts_completion(&invalid, &OK));
        }
        for index in 0..5 {
            let mut malformed = OK;
            malformed[index] ^= 0x200;
            assert!(!accepts_completion(&request, &malformed));
        }
        request[0] = COMPLETE;
        assert!(!accepts_completion(&request, &OK));
    }
}
