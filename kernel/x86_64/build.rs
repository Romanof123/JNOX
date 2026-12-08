use std::env;

fn main() {
    assert_eq!(env::var("TARGET").unwrap(), include_str!("../../arch/x86_64/target").trim());
    for (key, expected) in [
        ("JNOX_ARCH", "x86_64"), ("JNOX_BOARD", "pc"),
    ] {
        println!("cargo::rerun-if-env-changed={key}");
        if let Some(value) = env::var_os(key) {
            assert_eq!(value, expected, "x86 bring-up requires {key}={expected}");
        }
    }
    for key in ["JNOX_PROFILE", "JNOX_APP"] {
        println!("cargo::rerun-if-env-changed={key}");
    }
    println!("cargo::rustc-check-cfg=cfg(x86_schedule, values(\"fifo\", \"rr\"))");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_sync_ipc)");
    println!("cargo::rustc-check-cfg=cfg(x86_ipc_faults)");
    println!("cargo::rustc-check-cfg=cfg(x86_ipc_idle)");
    println!("cargo::rustc-check-cfg=cfg(x86_user)");
    println!("cargo::rustc-check-cfg=cfg(x86_user_fault)");
    println!("cargo::rustc-check-cfg=cfg(x86_native_apps)");
    println!("cargo::rustc-check-cfg=cfg(x86_supervision)");
    println!("cargo::rustc-check-cfg=cfg(x86_gpu_probe)");
    let profile = env::var("JNOX_PROFILE").unwrap_or_else(|_| "boot".into());
    let app = env::var("JNOX_APP").unwrap_or_else(|_| "boot".into());
    match (profile.as_str(), app.as_str()) {
        ("boot", "boot") => (),
        ("fixed", "fixed-fifo") => println!("cargo::rustc-cfg=x86_schedule=\"fifo\""),
        ("fixed", "fixed-rr") => println!("cargo::rustc-cfg=x86_schedule=\"rr\""),
        ("fixed", "ipc-sync" | "ipc-faults" | "ipc-idle" | "user-ipc" | "user-fault" | "native-apps" | "supervision" | "gpu-probe") => {
            println!("cargo::rustc-cfg=x86_schedule=\"fifo\"");
            println!("cargo::rustc-cfg=jnox_native_sync_ipc");
            if app == "ipc-faults" {
                println!("cargo::rustc-cfg=x86_ipc_faults");
            }
            if app == "ipc-idle" {
                println!("cargo::rustc-cfg=x86_ipc_idle");
            }
            if matches!(app.as_str(), "user-ipc" | "user-fault" | "native-apps" | "supervision" | "gpu-probe") {
                println!("cargo::rustc-cfg=x86_user");
                if app == "gpu-probe" {
                    println!("cargo::rustc-cfg=x86_gpu_probe");
                }
                if app == "supervision" {
                    println!("cargo::rustc-cfg=x86_supervision");
                }
                if matches!(app.as_str(), "native-apps" | "supervision" | "gpu-probe") {
                    println!("cargo::rustc-cfg=x86_native_apps");
                }
                if app == "user-fault" {
                    println!("cargo::rustc-cfg=x86_user_fault");
                }
            }
        }
        _ => panic!("unsupported x86 profile/app {profile}/{app}"),
    }
    println!("cargo::rerun-if-changed=../../arch/x86_64/target");
    println!("cargo::rerun-if-changed=../../arch/x86_64/pc.ld");
    println!("cargo::rustc-link-arg=--no-pie");
    println!("cargo::rustc-link-arg=-T{}/../../arch/x86_64/pc.ld", env!("CARGO_MANIFEST_DIR"));
    println!("cargo::rustc-link-arg=-zmax-page-size=4096");
}
