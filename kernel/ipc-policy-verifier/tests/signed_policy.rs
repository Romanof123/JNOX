use jnox_ipc_policy_verifier::{ARTIFACT_BYTES, PolicyError, verify};

// Independent fixed vector signed with Python cryptography's Ed25519 implementation.
// Only the public key and detached signature were retained.
const KEY: [u8; 32] = [
    0x49, 0x7a, 0xec, 0x30, 0xf9, 0x32, 0x32, 0xfe, 0xcf, 0xc8, 0x53, 0x17, 0x26, 0x84, 0x22, 0xb7,
    0x2f, 0x4d, 0x90, 0x44, 0x8f, 0x52, 0xa3, 0x99, 0x1b, 0x81, 0xdb, 0xbe, 0xb1, 0xff, 0x12, 0x64,
];
const SIGNATURE: [u8; 64] = [
    0xbd, 0xde, 0xe0, 0xf4, 0xc6, 0xae, 0xc5, 0x08, 0x6e, 0x05, 0x9b, 0x4e, 0x09, 0x6f, 0xa7, 0x0b,
    0x54, 0x08, 0x80, 0x0b, 0xc5, 0x5e, 0x57, 0x86, 0x21, 0xb7, 0x1d, 0xae, 0xdb, 0x57, 0x19, 0x1f,
    0x03, 0xbb, 0x4e, 0xa0, 0xfc, 0x55, 0x62, 0x67, 0xb5, 0xd4, 0x3d, 0x16, 0x32, 0xae, 0x71, 0xd8,
    0x2e, 0x95, 0x59, 0x33, 0x79, 0x44, 0x5a, 0xc1, 0x6b, 0x37, 0xa3, 0xa0, 0x5f, 0xb6, 0x7b, 0x0b,
];
const CEILINGS: [u8; 3] = [4, 4, 0];

fn fixture() -> ([u8; ARTIFACT_BYTES], [u8; 32]) {
    let digest = core::array::from_fn(|i| i as u8);
    let mut blob = [0u8; ARTIFACT_BYTES];
    blob[..8].copy_from_slice(b"JNXIPCG1");
    blob[8..10].copy_from_slice(&1u16.to_le_bytes());
    blob[10..12].copy_from_slice(&1u16.to_le_bytes());
    blob[16..24].copy_from_slice(&9u64.to_le_bytes());
    blob[24..56].copy_from_slice(&digest);
    blob[56] = 4;
    blob[64..].copy_from_slice(&SIGNATURE);
    (blob, digest)
}

#[test]
fn exact_signature_and_inclusive_floor() {
    let (blob, digest) = fixture();
    assert_eq!(verify(&blob, &digest, &KEY, 9, CEILINGS), Ok([4, 0, 0]));
    assert_eq!(
        verify(&blob, &digest, &KEY, 10, CEILINGS),
        Err(PolicyError::Stale)
    );
}

#[test]
fn package_and_route_ceilings_are_independent_constraints() {
    let (blob, digest) = fixture();
    assert_eq!(
        verify(&blob, &[1; 32], &KEY, 9, CEILINGS),
        Err(PolicyError::Package)
    );
    assert_eq!(
        verify(&blob, &digest, &KEY, 9, [0, 4, 0]),
        Err(PolicyError::Grants)
    );
}

#[test]
fn signature_covers_generation_identity_and_all_grants() {
    let (blob, digest) = fixture();
    for offset in [16, 24, 56, 57, 58, 64, 127] {
        let mut changed = blob;
        changed[offset] ^= 1;
        assert_eq!(
            verify(&changed, &digest, &KEY, 0, CEILINGS),
            Err(PolicyError::Signature)
        );
    }
    // The first byte 1 encodes the identity point. Strict verification rejects weak keys.
    let mut weak = [0; 32];
    weak[0] = 1;
    assert_eq!(
        verify(&blob, &digest, &weak, 9, CEILINGS),
        Err(PolicyError::Signature)
    );
}

#[test]
fn exact_size_version_algorithm_and_reserved_fields() {
    let (blob, digest) = fixture();
    assert_eq!(
        verify(&blob[..127], &digest, &KEY, 0, CEILINGS),
        Err(PolicyError::Length)
    );
    let mut extra = blob.to_vec();
    extra.push(0);
    assert_eq!(
        verify(&extra, &digest, &KEY, 0, CEILINGS),
        Err(PolicyError::Length)
    );
    for offset in [0, 8, 10, 12, 15, 59, 63] {
        let mut changed = blob;
        changed[offset] ^= 1;
        assert_eq!(
            verify(&changed, &digest, &KEY, 0, CEILINGS),
            Err(PolicyError::Format)
        );
    }
}
