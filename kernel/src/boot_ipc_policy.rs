//! Read a bounded firmware-supplied sidecar before EL0 and publish one decision.
use super::{fw_cfg::{fw_bytes, fw_select}, ipc, uart_write, unsigned, NATIVE_IPC_ROUTES};
use jnox_ipc_policy_verifier::{verify, PolicyError, ARTIFACT_BYTES};

#[path = "ipc_policy_audit.rs"]
mod audit;
use audit::{Audit, Effective, Restriction};

include!(concat!(env!("OUT_DIR"), "/boot_ipc_trust.rs"));
const NAME: &[u8] = b"opt/org.jnox/ipc-policy\0";
static mut AUDIT: Audit = Audit::new(AUDIT_READER, IDENTITY, Effective::Restricted { reason: Restriction::Unavailable });

pub(super) fn denied_call(caller: usize, target: usize) {
    // SyncIpc::call has already validated the two slots before returning EACCES.
    unsafe { (&mut *(&raw mut AUDIT)).denied_call(caller as u8, target as u8) }
}

pub(super) fn observe(caller: usize, frame: &mut super::NativeFrame) -> i64 {
    let result = unsafe { (&*(&raw const AUDIT)).read(caller, frame.x[0], frame.x[1]) };
    match result {
        Ok(words) => { frame.x[1..5].copy_from_slice(&words); 0 }
        Err(error) => { frame.x[1..5].fill(0); i64::from(error) }
    }
}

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
    let verified = artifact().ok_or(Restriction::Unavailable).and_then(|bytes| {
        let routes = verify(&bytes, &IDENTITY, &PUBLIC_KEY, FLOOR, NATIVE_IPC_ROUTES).map_err(|error| match error {
            PolicyError::Length => Restriction::Length,
            PolicyError::Format => Restriction::Format,
            PolicyError::PublicKey => Restriction::PublicKey,
            PolicyError::Signature => Restriction::Signature,
            PolicyError::Stale => Restriction::Stale,
            PolicyError::Package => Restriction::Package,
            PolicyError::Grants => Restriction::Grants,
        })?;
        let generation = u64::from_le_bytes(bytes[16..24].try_into().unwrap());
        Ok((routes, generation))
    });
    let effective = match verified {
        Ok((routes, generation)) => {
            ipc::install_boot_routes(routes);
            uart_write(b"JNOX IPC POLICY accepted\n");
            uart_write(b"JNOX IPC POLICY generation=");
            unsigned(generation);
            uart_write(b"\n");
            Effective::Active { generation, routes }
        }
        Err(reason) => {
            ipc::install_boot_routes([0; 3]);
            uart_write(b"JNOX IPC POLICY denied\n");
            Effective::Restricted { reason }
        }
    };
    // Installation and SVC handling are serialized on CPU0. No EL0 caller exists yet.
    unsafe { AUDIT = Audit::new(AUDIT_READER, IDENTITY, effective); }
}
