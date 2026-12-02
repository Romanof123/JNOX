use permit_sdk::{encode, Error, Permit, Receiver, Snapshot, FRAME_BYTES};

fn frame(sequence: u64, issue: u64, permit: bool) -> [u8; FRAME_BYTES] {
    encode(Permit { generation: 1, sequence, issue, permit }).unwrap()
}

fn exercise(mut receiver: Receiver, valid: &[u8; FRAME_BYTES], corrupt: &[u8; FRAME_BYTES],
            expected: Snapshot) {
    let before = receiver.snapshot();
    assert_eq!(receiver.accept(corrupt, || 20), Err(Error::Crc));
    assert_eq!(receiver.snapshot(), before);
    receiver.accept(valid, || 20).unwrap();
    assert_eq!(receiver.snapshot(), expected);
}

fn flip(bytes: &mut [u8; FRAME_BYTES], bit: usize) {
    bytes[bit / 8] ^= 1 << (bit % 8);
}

fn main() {
    let mut receiver = Receiver::new(1000).unwrap();
    receiver.begin_activation(0).unwrap();
    receiver.open(2, 1, 0).unwrap();
    let first = frame(1, 0, true);
    assert_eq!(&first[40..], &0xe3566e70u32.to_le_bytes());
    receiver.accept(&first, || 0).unwrap();
    receiver.begin_activation(10).unwrap();
    receiver.accept(&frame(2, 10, true), || 10).unwrap();
    receiver.rearm(2, 1, 10).unwrap();
    receiver.begin_activation(20).unwrap();
    assert!(receiver.snapshot().enabled && receiver.snapshot().sequence == 2);

    let successor = frame(3, 20, false);
    let mut control = receiver;
    control.accept(&successor, || 20).unwrap();
    let expected = control.snapshot();
    assert!(!expected.enabled && expected.sequence == 3 && expected.issue == Some(20));
    let mut single = [0u32; 2];
    let mut paired = [0u32; 3];
    for first_bit in 0..FRAME_BYTES * 8 {
        let mut one = successor;
        flip(&mut one, first_bit);
        exercise(receiver, &successor, &one, expected);
        let first_is_crc = usize::from(first_bit >= 40 * 8);
        single[first_is_crc] += 1;
        for second_bit in first_bit + 1..FRAME_BYTES * 8 {
            let mut two = one;
            flip(&mut two, second_bit);
            exercise(receiver, &successor, &two, expected);
            paired[first_is_crc + usize::from(second_bit >= 40 * 8)] += 1;
        }
    }
    println!("{} {} {} {} {}", single[0], single[1], paired[0], paired[1], paired[2]);
}
