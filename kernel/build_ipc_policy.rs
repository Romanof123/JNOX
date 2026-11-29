//! Put the installation trust root and package identity in the built kernel.
use std::{env, fs, path::PathBuf};

fn bytes(hex: &str) -> Vec<u8> {
    assert!(hex.len() == 64 && hex.bytes().all(|b| b.is_ascii_hexdigit()), "expected 32 bytes of hex");
    (0..64).step_by(2).map(|n| u8::from_str_radix(&hex[n..n + 2], 16).unwrap()).collect()
}

pub fn configure(eligible: bool) -> bool {
    println!("cargo::rustc-check-cfg=cfg(jnox_boot_ipc_policy)");
    let key = super::selector("JNOX_IPC_POLICY_PUBKEY");
    let identity = super::selector("JNOX_IPC_POLICY_IDENTITIES");
    let floor = super::selector("JNOX_IPC_POLICY_FLOOR");
    if key.is_none() && identity.is_none() && floor.is_none() { return false; }
    assert!(eligible && env::var_os("CARGO_FEATURE_BOOT_IPC_POLICY").is_some(), "unsupported signed IPC profile");
    let key = bytes(&key.expect("no IPC policy verification key"));
    let identity = bytes(&identity.expect("no IPC policy package ID"));
    let floor: u64 = floor.expect("no IPC policy generation floor").parse().expect("invalid IPC policy floor");
    assert!(floor > 0);
    let config = format!("const PUBLIC_KEY: [u8;32] = {key:?};\nconst IDENTITY: [u8;32] = {identity:?};\nconst FLOOR: u64 = {floor};\n");
    fs::write(PathBuf::from(env::var_os("OUT_DIR").unwrap()).join("boot_ipc_trust.rs"), config).unwrap();
    println!("cargo::rustc-cfg=jnox_boot_ipc_policy");
    true
}
