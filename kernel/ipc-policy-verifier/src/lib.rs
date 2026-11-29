//! Startup verification of the v1 JNOX three-slot IPC grant file (REQ-011).
#![no_std]
#![forbid(unsafe_code)]

use ed25519_dalek::{Signature, VerifyingKey};

const SIGNED_BYTES: usize = 64;
pub const ARTIFACT_BYTES: usize = SIGNED_BYTES + 64;
const SLOT_BITS: u8 = 0b111;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum PolicyError {
    Length,
    Format,
    PublicKey,
    Signature,
    Stale,
    Package,
    Grants,
}

/// Returns the complete grant set only after authenticating the signed body,
/// checking its generation and package binding, and enforcing each slot ceiling.
/// All trust parameters come from the installed OS image, independently of `blob`.
pub fn verify(
    blob: &[u8],
    package_digest: &[u8; 32],
    public_key: &[u8; 32],
    min_generation: u64,
    max_masks: [u8; 3],
) -> Result<[u8; 3], PolicyError> {
    if blob.len() != ARTIFACT_BYTES {
        return Err(PolicyError::Length);
    }
    let (body, signature) = blob.split_at(SIGNED_BYTES);
    if &body[..8] != b"JNXIPCG1"
        || body[8..10] != 1u16.to_le_bytes()
        || body[10..12] != 1u16.to_le_bytes()
        || body[12..16] != [0; 4]
        || body[59..64] != [0; 5]
    {
        return Err(PolicyError::Format);
    }
    let key = VerifyingKey::from_bytes(public_key).map_err(|_| PolicyError::PublicKey)?;
    let signature = Signature::from_slice(signature).map_err(|_| PolicyError::Length)?;
    key.verify_strict(body, &signature)
        .map_err(|_| PolicyError::Signature)?;

    let generation = u64::from_le_bytes(body[16..24].try_into().map_err(|_| PolicyError::Length)?);
    if generation < min_generation {
        return Err(PolicyError::Stale);
    }
    if body[24..56] != package_digest[..] {
        return Err(PolicyError::Package);
    }
    let masks = [body[56], body[57], body[58]];
    for (mask, ceiling) in masks.iter().zip(max_masks) {
        if mask & !(ceiling & SLOT_BITS) != 0 {
            return Err(PolicyError::Grants);
        }
    }
    Ok(masks)
}
