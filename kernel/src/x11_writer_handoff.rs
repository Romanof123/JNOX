//! One package-declared transfer of the tmpfs and X11 directory writer.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Phase { Unarmed, Armed, Delivered, Transferred, Canceled }

pub(crate) struct Handoff {
    broker: usize,
    primary: usize,
    successor: usize,
    writer: Option<usize>,
    phase: Phase,
}

impl Handoff {
    pub(crate) const fn new(broker: usize, primary: usize, successor: usize) -> Self {
        assert!(broker != primary && primary != successor && successor != broker);
        Self { broker, primary, successor, writer: Some(primary), phase: Phase::Armed }
    }

    pub(crate) const fn new_unarmed(broker: usize, primary: usize, successor: usize) -> Self {
        Self { phase: Phase::Unarmed, ..Self::new(broker, primary, successor) }
    }

    pub(crate) fn arm(&mut self, primary: u64, successor: u64) -> i64 {
        if primary != self.primary as u64 || successor != self.successor as u64 { return -22; }
        if self.writer != Some(self.primary) || !matches!(self.phase, Phase::Unarmed | Phase::Armed) {
            return -116;
        }
        self.phase = Phase::Armed;
        0
    }

    pub(crate) fn canceled(&self) -> bool { self.phase == Phase::Canceled }

    pub(crate) fn admitted_successor(&self, slot: usize) -> bool {
        self.phase == Phase::Transferred && self.successor == slot && self.writer == Some(slot)
    }

    pub(crate) fn exit(&mut self, slot: usize) {
        if self.writer == Some(slot) { self.writer = None; }
        if slot == self.broker || slot == self.successor || slot == self.primary && self.phase == Phase::Unarmed {
            self.phase = Phase::Canceled;
        }
    }

    // Called only when EL1 completes an authenticated token-zero broker receive.
    pub(crate) fn delivery_word(&mut self, broker: usize, dead: usize) -> u64 {
        if self.phase == Phase::Armed && broker == self.broker && dead == self.primary && self.writer.is_none() {
            self.phase = Phase::Delivered;
            return self.successor as u64 + 1;
        }
        0
    }

    pub(crate) fn acknowledge(&mut self, issuer: usize, primary: u64, successor: u64) -> i64 {
        if issuer != self.broker { return -13; }
        if primary != self.primary as u64 || successor != self.successor as u64 { return -22; }
        match self.phase {
            Phase::Unarmed | Phase::Armed => -11,
            Phase::Canceled => -3,
            Phase::Transferred => 0,
            Phase::Delivered => {
                self.writer = Some(self.successor);
                self.phase = Phase::Transferred;
                0
            }
        }
    }

    pub(crate) fn grants(&self, boot: i64) -> i64 {
        let other = boot & !(3 << (2 * self.primary) | 3 << (2 * self.successor));
        other | self.writer.map_or(0, |slot| 3 << (2 * slot))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unarmed_exit_cancels_and_armed_exit_needs_ack_for_the_same_pair() {
        let mut h = Handoff::new_unarmed(3, 1, 5);
        assert!(!h.admitted_successor(5));
        h.exit(1);
        assert!(h.canceled());
        assert_eq!(h.delivery_word(3, 1), 0);
        assert_eq!(h.arm(1, 5), -116);
        let mut h = Handoff::new_unarmed(3, 1, 5);
        assert_eq!(h.arm(1, 2), -22);
        assert_eq!(h.arm(1, 5), 0);
        h.exit(1);
        assert_eq!(h.delivery_word(3, 1), 6);
        assert!(!h.admitted_successor(5));
        assert_eq!(h.acknowledge(4, 1, 5), -13);
        assert_eq!(h.grants(12), 0);
        assert_eq!(h.acknowledge(3, 1, 5), 0);
        assert_eq!(h.grants(12), 3 << 10);
        assert!(h.admitted_successor(5));
        assert!((0..5).all(|slot| !h.admitted_successor(slot)));
        h.exit(5);
        assert!(!h.admitted_successor(5));
    }

    #[test]
    fn only_the_designated_broker_can_commit_a_delivered_retirement_once() {
        let mut h = Handoff::new(2, 1, 0);
        // An unrelated slot keeps a read grant throughout.
        let other = 1 << 6;
        let boot = (3 << 2) | other;
        assert_eq!(h.delivery_word(2, 1), 0);
        assert_eq!(h.acknowledge(2, 1, 0), -11);
        assert_eq!(h.grants(boot), boot);
        h.exit(1);
        assert_eq!(h.acknowledge(2, 1, 0), -11);
        assert_eq!(h.delivery_word(2, 0), 0);
        assert_eq!(h.delivery_word(0, 1), 0);
        assert_eq!(h.delivery_word(2, 1), 1);
        assert_eq!(h.delivery_word(2, 1), 0);
        assert_eq!(h.acknowledge(0, 1, 0), -13);
        assert_eq!(h.acknowledge(2, 1, 2), -22);
        assert_eq!(h.acknowledge(2, 0, 1), -22);
        assert_eq!(h.grants(boot), other);
        for _ in 0..2 {
            assert_eq!(h.acknowledge(2, 1, 0), 0);
            assert_eq!(h.grants(boot), other | 3);
        }
        h.exit(0);
        assert_eq!(h.grants(boot), other);
        assert_eq!(h.acknowledge(2, 1, 0), -3);
    }

    #[test]
    fn losing_broker_or_successor_cancels_an_uncommitted_transfer() {
        for lost in [0, 2] {
            for before in [false, true] {
                let mut h = Handoff::new(2, 1, 0);
                if before { h.exit(lost); }
                h.exit(1);
                assert_eq!(h.delivery_word(2, 1), if before { 0 } else { 1 });
                if !before { h.exit(lost); }
                assert_eq!(h.acknowledge(2, 1, 0), -3);
                assert_eq!(h.grants(3 << 2), 0);
            }
        }
    }
}
