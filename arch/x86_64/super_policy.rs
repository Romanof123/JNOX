//! Validate the trusted boot package's x86 completion policy before starting either app.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct Policy {
    pub period_us: u64,
    pub priority: u8,
    pub deadline_us: u64,
    pub fault_us: Option<u64>,
}

#[derive(Debug, PartialEq, Eq)]
pub(super) enum Error {
    Header,
    Slot,
    Timing,
}

fn slot(row: &[u8; 20], tag: &[u8; 4]) -> Result<Policy, Error> {
    if &row[..4] != tag || row[4] == 0 || row[6..8] != [0, 0] {
        return Err(Error::Slot);
    }
    let milliseconds =
        |at: usize| -> u64 { u64::from(u32::from_le_bytes(row[at..at + 4].try_into().unwrap())) };
    let period = milliseconds(8);
    let deadline = milliseconds(12);
    let fault = milliseconds(16);
    if deadline == 0 || deadline > period {
        return Err(Error::Timing);
    }
    let fault_us = match (row[5], fault) {
        (0, 0) => None,
        (1, ms) if deadline <= ms && ms < period => Some(ms * 1000),
        _ => return Err(Error::Timing),
    };
    Ok(Policy {
        period_us: period * 1000,
        priority: row[4],
        deadline_us: deadline * 1000,
        fault_us,
    })
}

pub(super) fn decode(bytes: &[u8]) -> Result<[Policy; 2], Error> {
    // Magic, u16 version and u16 slot count, all in little-endian order.
    if bytes.len() != 48 || &bytes[..8] != b"XSP1\x01\0\x02\0" {
        return Err(Error::Header);
    }
    Ok([
        slot(bytes[8..28].try_into().unwrap(), b"rust")?,
        slot(bytes[28..48].try_into().unwrap(), b"c\0\0\0")?,
    ])
}

#[cfg(test)]
mod tests {
    use super::*;

    const IMAGE: &[u8; 48] = b"XSP1\x01\0\x02\0rust\x08\0\0\0\x50\0\0\0\x40\0\0\0\0\0\0\0c\0\0\0\x07\x01\0\0\xa0\0\0\0\x12\0\0\0\x19\0\0\0";

    #[test]
    fn decodes_policy_units_and_actions() {
        let [fast, slow] = decode(IMAGE).unwrap();
        assert_eq!(
            (fast.period_us, fast.deadline_us, fast.fault_us),
            (80_000, 64_000, None)
        );
        assert_eq!((slow.priority, slow.fault_us), (7, Some(25_000)));
    }

    #[test]
    fn rejects_values_even_when_host_compiler_is_bypassed() {
        assert!(decode(&IMAGE[..47]).is_err());
        for (offset, value) in [
            (4, 2),
            (6, 3),
            (8, b'c'),
            (12, 0),
            (14, 1),
            (16, 0),
            (20, 0),
            (24, 1),
            (28, b'r'),
            (33, 2),
            (40, 26),
            (44, 160),
        ] {
            let mut bad = *IMAGE;
            bad[offset] = value;
            assert!(decode(&bad).is_err(), "accepted byte {offset} = {value}");
        }
    }
}
