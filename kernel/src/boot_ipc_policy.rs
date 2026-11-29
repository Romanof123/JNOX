//! Read a bounded firmware-supplied sidecar before EL0 and publish one decision.
use super::{fw_cfg::{fw_bytes, fw_select}, ipc, uart_write, unsigned, NATIVE_IPC_ROUTES};
use jnox_ipc_policy_verifier::{verify, ARTIFACT_BYTES};

include!(concat!(env!("OUT_DIR"), "/boot_ipc_trust.rs"));
const NAME: &[u8] = b"opt/org.jnox/ipc-policy\0";

fn artifact() -> Option<[u8; ARTIFACT_BYTES]> {
    fw_select(0);
    if fw_bytes::<4>() != *b"QEMU" { return None; }
    fw_select(0x19);
    let count = u32::from_be_bytes(fw_bytes());
    if count > 256 { return None; }
    let mut selector = None;
    for _ in 0..count {
        let size = u32::from_be_bytes(fw_bytes());
        let key = u16::from_be_bytes(fw_bytes());
        let reserved = fw_bytes::<2>();
        let name = fw_bytes::<56>();
        if name.starts_with(NAME) {
            if selector.is_some() || size != ARTIFACT_BYTES as u32 || reserved != [0; 2] || !(0x20..0x4000).contains(&key) {
                return None;
            }
            selector = Some(key);
        }
    }
    fw_select(selector?);
    Some(fw_bytes())
}

pub(super) fn install() {
    let verified = artifact().and_then(|bytes| {
        let masks = verify(&bytes, &IDENTITY, &PUBLIC_KEY, FLOOR, NATIVE_IPC_ROUTES).ok()?;
        let generation = u64::from_le_bytes(bytes[16..24].try_into().ok()?);
        Some((masks, generation))
    });
    if let Some((masks, generation)) = verified {
        ipc::install_boot_routes(masks);
        uart_write(b"JNOX IPC POLICY accepted\n");
        uart_write(b"JNOX IPC POLICY generation=");
        unsigned(generation);
        uart_write(b"\n");
    } else {
        ipc::install_boot_routes([0; 3]);
        uart_write(b"JNOX IPC POLICY denied\n");
    }
}
