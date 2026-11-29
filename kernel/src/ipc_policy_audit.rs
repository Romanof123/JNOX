//! Read-only operator view for the three-slot external synchronous IPC policy.
//! The masked CPU0 kernel boundary serializes installation, denials and reads.

const CAPACITY: usize = 8;
pub const STATUS: u64 = 0;
pub const IDENTITY: u64 = 1;
pub const COUNTERS: u64 = 2;
pub const EVENT: u64 = 3;

#[derive(Clone, Copy)]
#[repr(u8)]
pub enum Restriction {
    Unavailable = 1,
    Length,
    Format,
    PublicKey,
    Signature,
    Stale,
    Package,
    Grants,
}

#[derive(Clone, Copy)]
pub enum Effective {
    Active { generation: u64, routes: [u8; 3] },
    Restricted { reason: Restriction },
}

#[derive(Clone, Copy)]
struct Denial {
    caller: u8,
    target: u8,
}

pub struct Audit {
    reader: Option<usize>,
    package: [u8; 32],
    policy: Effective,
    denials: [Denial; CAPACITY],
    newest: u64,
    lost: u64,
}

impl Audit {
    pub const fn new(reader: Option<usize>, package: [u8; 32], policy: Effective) -> Self {
        Self {
            reader,
            package,
            policy,
            denials: [Denial { caller: 0, target: 0 }; CAPACITY],
            newest: 0,
            lost: 0,
        }
    }

    // Called only after the endpoint has returned EACCES for a valid target.
    // No request word, pointer, token or policy signing data enters this API.
    pub fn denied_call(&mut self, caller: u8, target: u8) {
        let Some(sequence) = self.newest.checked_add(1) else {
            self.lost = self.lost.saturating_add(1);
            return;
        };
        if sequence > CAPACITY as u64 {
            self.lost = self.lost.saturating_add(1);
        }
        self.denials[Self::index(sequence)] = Denial { caller, target };
        self.newest = sequence;
    }

    fn index(sequence: u64) -> usize {
        ((sequence - 1) % CAPACITY as u64) as usize
    }

    fn oldest(&self) -> u64 {
        if self.newest == 0 { 0 } else { self.newest.saturating_sub(CAPACITY as u64 - 1).max(1) }
    }

    pub fn read(&self, caller: usize, selector: u64, sequence: u64) -> Result<[u64; 4], i32> {
        if self.reader != Some(caller) { return Err(-13); }
        if selector != EVENT && sequence != 0 { return Err(-22); }
        match selector {
            STATUS => Ok(match self.policy {
                Effective::Active { generation, routes: [a, b, c] } => {
                    [0, generation, u32::from_le_bytes([a, b, c, 0]) as u64, 0]
                }
                Effective::Restricted { reason } => [reason as u64, 0, 0, 0],
            }),
            IDENTITY => {
                let mut words = [0u64; 4];
                for (word, bytes) in words.iter_mut().zip(self.package.chunks_exact(8)) {
                    *word = u64::from_le_bytes(bytes.try_into().unwrap());
                }
                Ok(words)
            }
            COUNTERS => Ok([CAPACITY as u64, self.oldest(), self.newest, self.lost]),
            EVENT => {
                if sequence == 0 || sequence < self.oldest() || sequence > self.newest {
                    return Err(-2);
                }
                let entry = self.denials[Self::index(sequence)];
                Ok([sequence, u64::from(entry.caller), u64::from(entry.target), 21])
            }
            _ => Err(-22),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn active(reader: Option<usize>) -> Audit {
        Audit::new(reader, [0x71; 32], Effective::Active { generation: 17, routes: [4, 0, 0] })
    }

    #[test]
    fn reads_require_the_separate_observer_grant_before_query_validation() {
        for audit in [active(None), active(Some(2))] {
            for selector in [STATUS, IDENTITY, COUNTERS, EVENT, u64::MAX] {
                assert_eq!(audit.read(0, selector, u64::MAX), Err(-13));
                assert_eq!(audit.read(1, selector, 0), Err(-13));
            }
        }
        assert_eq!(active(None).read(2, COUNTERS, 0), Err(-13));
    }

    #[test]
    fn reports_actual_state_and_package_without_mutating_the_view() {
        let package = core::array::from_fn(|i| i as u8);
        let audit = Audit::new(Some(2), package, Effective::Restricted { reason: Restriction::Signature });
        assert_eq!(audit.read(2, STATUS, 0), Ok([5, 0, 0, 0]));
        assert_eq!(audit.read(2, IDENTITY, 0).unwrap().map(u64::to_le_bytes).concat(), package);
        let audit = active(Some(2));
        assert_eq!(audit.read(2, STATUS, 0), Ok([0, 17, 4, 0]));
        assert_eq!(audit.read(2, STATUS, 1), Err(-22));
        assert_eq!(audit.read(2, 4, 0), Err(-22));
        assert_eq!(audit.read(2, COUNTERS, 0), Ok([8, 0, 0, 0]));
    }

    #[test]
    fn ring_preserves_caller_and_target_and_accounts_for_evictions() {
        let mut audit = active(Some(2));
        for sequence in 1..=19u64 {
            audit.denied_call((sequence % 2) as u8, (sequence % 3) as u8);
        }
        assert_eq!(audit.read(2, COUNTERS, 0), Ok([8, 12, 19, 11]));
        for sequence in [0, 1, 11, 20, u64::MAX] {
            assert_eq!(audit.read(2, EVENT, sequence), Err(-2));
        }
        for sequence in 12..=19 {
            assert_eq!(audit.read(2, EVENT, sequence), Ok([sequence, sequence % 2, sequence % 3, 21]));
        }
        assert_eq!(audit.read(2, STATUS, 0), Ok([0, 17, 4, 0]));
    }

    #[test]
    fn sequence_and_loss_saturate_without_relabeling_retained_events() {
        let mut audit = active(Some(2));
        audit.newest = u64::MAX - 1;
        audit.lost = u64::MAX - 2;
        audit.denied_call(0, 2);
        audit.denied_call(1, 2);
        audit.denied_call(1, 2);
        assert_eq!(audit.read(2, COUNTERS, 0), Ok([8, u64::MAX - 7, u64::MAX, u64::MAX]));
        assert_eq!(audit.read(2, EVENT, u64::MAX), Ok([u64::MAX, 0, 2, 21]));
    }
}
