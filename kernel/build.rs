#[allow(dead_code, unexpected_cfgs)]
#[path = "src/feedback_policy.rs"]
mod feedback_policy;
#[allow(dead_code, unexpected_cfgs)]
#[path = "src/proportional_policy.rs"]
mod proportional_policy;

mod build_native_extension;
mod build_task_policy;
#[path = "src/native_env.rs"]
mod native_env;
use std::env;
mod build_native_hierarchy;

fn selector(key: &str) -> Option<String> {
    println!("cargo::rerun-if-env-changed={key}");
    match env::var(key) {
        Ok(value) => Some(value),
        Err(env::VarError::NotPresent) => None,
        Err(error) => panic!("invalid {key}: {error}"),
    }
}

fn verify_ap_report(directory: &std::path::Path, digest: &str) {
    // build.rs is compiled for the host, independently of the kernel target.
    #[cfg(windows)]
    let (tool, args): (&str, &[&str]) = ("certutil.exe", &["-hashfile", "ap-report.txt", "SHA256"]);
    #[cfg(not(windows))]
    let (tool, args): (&str, &[&str]) = ("sha256sum", &["ap-report.txt"]);
    let result = std::process::Command::new(tool).args(args).current_dir(directory)
        .output().unwrap_or_else(|error| panic!("run {tool}: {error}"));
    let stdout = String::from_utf8_lossy(&result.stdout);
    #[cfg(windows)]
    let matches = stdout.lines().any(|line| line.trim().eq_ignore_ascii_case(digest));
    #[cfg(not(windows))]
    let matches = stdout.split_ascii_whitespace().next() == Some(digest);
    assert!(result.status.success() && matches, "aperiodic report digest mismatch");
}

// Bind the exact embedded report bytes to the integrator's independently approved pin.
fn configure_ap_admission(profile: Option<&str>) {
    println!("cargo::rustc-check-cfg=cfg(jnox_ap_admission)");
    let mode = selector("JNOX_AP_MODE");
    let report = selector("JNOX_AP_REPORT");
    let pin = selector("JNOX_AP_REPORT_SHA256");
    if mode.as_deref() != Some("admission") {
        assert!(mode.is_none() || (mode.as_deref() == Some("engineering") && profile == Some("aperiodic")),
                "invalid JNOX_AP_MODE");
        assert!(report.is_none() && pin.is_none(), "aperiodic cost inputs require admission mode");
        return;
    }
    assert!(profile == Some("aperiodic") && env::var_os("JNOX_APERIODIC_LATE").is_none(),
            "admission requires a normal aperiodic workload");
    let directory = std::path::PathBuf::from(env::var_os("OUT_DIR").unwrap());
    let output = directory.join("ap-report.txt");
    match (report, pin) {
        (None, None) => std::fs::write(&output, b"").unwrap(),
        (Some(path), Some(digest)) => {
            assert!(digest.len() == 64 && digest.bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f')),
                    "invalid JNOX_AP_REPORT_SHA256");
            assert!(!path.is_empty() && !path.contains(['\r', '\n']), "invalid JNOX_AP_REPORT");
            let source = std::fs::canonicalize(path).expect("resolve aperiodic report");
            println!("cargo::rerun-if-changed={}", source.display());
            std::fs::copy(source, &output).expect("copy approved aperiodic report");
            verify_ap_report(&directory, &digest);
            println!("cargo::rustc-env=JNOX_AP_APPROVED_SHA256={digest}");
        }
        _ => panic!("supply both aperiodic report and independently approved digest"),
    }
    println!("cargo::rustc-cfg=jnox_ap_admission");
}

// Cargo exposes the expanded set, not the --all-features flag. Read the
// package's own feature keys so a partial set cannot impersonate that legacy
// invocation when new features are added.
fn all_package_features_enabled() -> bool {
    let manifest = include_str!("Cargo.toml");
    let (_, features) = manifest.split_once("[features]").expect("package feature table");
    features.lines().map(str::trim)
        .take_while(|line| !line.starts_with('['))
        .filter(|line| !line.starts_with('#'))
        .filter_map(|line| line.split_once('=').map(|(key, _)| key.trim()))
        .all(|name| {
            let key = name.replace('-', "_").to_ascii_uppercase();
            env::var_os(format!("CARGO_FEATURE_{key}")).is_some()
        })
}

fn main() {
    validate_architecture();
    let profile = selector("JNOX_PROFILE");
    println!("cargo::rustc-check-cfg=cfg(jnox_task_policy)");
    println!("cargo::rerun-if-changed=build_task_policy.rs");
    println!("cargo::rerun-if-changed=native/elf.rs");
    println!("cargo::rerun-if-changed=src/native_v1_note.rs");
    let task_bin = selector("JNOX_TASK_POLICY_BIN");
    let task_hash = selector("JNOX_TASK_POLICY_SHA256");
    assert!(profile.as_deref() == Some("task-policy") || (task_bin.is_none() && task_hash.is_none()),
            "task policy binary and digest require JNOX_PROFILE=task-policy");
    let app = selector("JNOX_APP");
    configure_ap_admission(profile.as_deref());
    println!("cargo::rustc-check-cfg=cfg(jnox_batch_telemetry)");
    if let Some(workload) = selector("JNOX_BATCH_WORKLOAD") {
        assert!(workload == "telemetry" && profile.as_deref() == Some("batch"),
                "JNOX_BATCH_WORKLOAD=telemetry requires the batch profile");
        println!("cargo::rustc-cfg=jnox_batch_telemetry");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_batch_trace)");
    if let Some(value) = selector("JNOX_BATCH_TRACE") {
        assert!(value == "1" && profile.as_deref() == Some("batch"), "JNOX_BATCH_TRACE=1 requires batch profile");
        println!("cargo::rustc-cfg=jnox_batch_trace");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_group_trace)");
    if let Some(value) = selector("JNOX_GROUP_TRACE") {
        assert!(value == "1" && profile.as_deref() == Some("groups"),
                "JNOX_GROUP_TRACE requires 1 and JNOX_PROFILE=groups");
        println!("cargo::rustc-cfg=jnox_group_trace");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_mlfq_wake)");
    println!("cargo::rustc-check-cfg=cfg(jnox_mlq_admission)");
    println!("cargo::rustc-check-cfg=cfg(jnox_multilevel_limits)");
    println!("cargo::rustc-check-cfg=cfg(jnox_multilevel)");
    println!("cargo::rustc-check-cfg=cfg(jnox_multilevel_trace)");
    println!(r#"cargo::rustc-check-cfg=cfg(jnox_app, values("mlq", "mlfq", "mlq-blocked", "mlq-exited", "mlq-saturated", "mlfq-delayed", "mlq-admit", "mlq-refuse", "mlfq-wake", "mlfq-wake-refuse"))"#);
    if let Some(value) = selector("JNOX_MULTILEVEL_TRACE") {
        assert!(value == "1" && profile.as_deref() == Some("multilevel"),
                "JNOX_MULTILEVEL_TRACE=1 requires multilevel profile");
        println!("cargo::rustc-cfg=jnox_multilevel_trace");
    }
    println!(r#"cargo::rustc-check-cfg=cfg(jnox_control)"#);
    println!(r#"cargo::rustc-check-cfg=cfg(jnox_control_dm)"#);
    println!(r#"cargo::rustc-check-cfg=cfg(jnox_control_case, values("handoff-healthy", "handoff-loss", "healthy", "loss", "late", "demand", "worst", "tie", "early-command", "expired-command", "no-command", "missing-permit", "invalid", "silence", "saturation", "recovery", "old-generation"))"#);
    let scenario = selector("JNOX_CONTROL_CASE");
    println!("cargo::rustc-check-cfg=cfg(jnox_control_cold)");
    let cold = selector("JNOX_CONTROL_COLD");
    if let Some(mode) = cold.as_deref() {
        assert!(mode == "diagnostic" && profile.as_deref() == Some("periodic")
            && scenario.as_deref() == Some("healthy"),
            "JNOX_CONTROL_COLD requires diagnostic, periodic and explicit healthy");
        println!("cargo::rustc-cfg=jnox_control_cold");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_control_descriptor)");
    let descriptor = selector("JNOX_CONTROL_DESCRIPTOR");
    let markers = selector("JNOX_CONTROL_MARKERS");
    println!("cargo::rustc-check-cfg=cfg(jnox_permit_phase)");
    println!("cargo::rustc-check-cfg=cfg(jnox_permit_anchor)");
    println!("cargo::rustc-check-cfg=cfg(jnox_permit_off)");
    let permit_arm=selector("JNOX_PERMIT_PHASE");
    if let Some(mode)=selector("JNOX_PERMIT_PHASE_MODE") {
        assert!(mode=="characterize-off" && permit_arm.is_some(),"JNOX_PERMIT_PHASE_MODE requires characterize-off and an A1/A2 arm");
        println!("cargo::rustc-cfg=jnox_permit_off");
    }
    if let Some(arm)=permit_arm {
        assert!(descriptor.as_deref()==Some("1") && matches!(arm.as_str(),"nominal"|"anchor"),
            "JNOX_PERMIT_PHASE requires nominal or anchor and JNOX_CONTROL_DESCRIPTOR=1");
        println!("cargo::rustc-cfg=jnox_permit_phase");
        if arm=="anchor" {println!("cargo::rustc-cfg=jnox_permit_anchor")}
    }
    if let Some(value) = descriptor.as_deref() {
        assert!(value == "1" && profile.as_deref() == Some("periodic")
            && matches!(app.as_deref(), Some("control-rm" | "control-dm"))
            && scenario.as_deref() == Some("healthy"),
            "JNOX_CONTROL_DESCRIPTOR=1 requires ordinary periodic healthy RM or DM");
        assert!(cold.is_none() && markers.is_none(),
            "control descriptor, cold and marker comparison arms must be built separately");
        println!("cargo::rustc-cfg=jnox_control_descriptor");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_control_markers)");
    if let Some(value) = markers.as_deref() {
        assert!(descriptor.is_none() && cold.is_none(),
            "control marker, descriptor and cold comparison arms must be built separately");
        assert!(value == "1" && profile.as_deref() == Some("periodic")
            && matches!(app.as_deref(), Some("control-rm" | "control-dm"))
            && scenario.as_deref() == Some("healthy"),
            "JNOX_CONTROL_MARKERS=1 requires ordinary healthy periodic control-rm or control-dm");
        println!("cargo::rustc-cfg=jnox_control_markers");
    }
    let trace = selector("JNOX_FIXED_TRACE");
    println!("cargo::rustc-check-cfg=cfg(jnox_fixed_trace)");
    if let Some(value) = trace.as_deref() {
        assert!(value == "1", "JNOX_FIXED_TRACE must be unset or 1");
        assert!(
            profile.as_deref() == Some("fixed"),
            "JNOX_FIXED_TRACE requires JNOX_PROFILE=fixed"
        );
        println!("cargo::rustc-cfg=jnox_fixed_trace");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_batch)");
    println!(r#"cargo::rustc-check-cfg=cfg(jnox_fixed)"#);
    println!(r#"cargo::rustc-check-cfg=cfg(jnox_app, values("fixed-fifo", "fixed-rr", "fixed-empty", "fixed-delayed", "fixed-ties", "fixed-late", "coop-events", "coop-single", "coop-bounded", "batch-sjf", "batch-srtf", "batch-hrrn"))"#);
    println!("cargo::rerun-if-env-changed=JNOX_BOARD");
    println!("cargo::rustc-check-cfg=cfg(jnox_pi4)");
    // A single selected backend owns the vector table. Cargo sets these
    // variables for enabled features and rebuilds the script for a new set.
    let legacy_bench = [
        ("COOP", "coop"),
        ("BATCH", "batch"),
        ("DEADLINE", "deadline"),
        ("APERIODIC", "aperiodic"),
        ("SMP", "smp"),
        ("MUTEX", "mutex"),
        ("MULTILEVEL", "multilevel"),
        ("AMC", "amc"),
        ("PROPORTIONAL", "proportional"),
        ("VRUNTIME", "vruntime"),
        ("EEVDF", "eevdf"),
        ("EEVDF_WAKE", "eevdf_wake"),
        ("EEVDF_DYNAMIC", "eevdf_dynamic"),
        ("HIERARCHY", "hierarchy"),
        ("POWER", "power"),
        ("EXTENSION", "extension"),
        ("PARTITION", "partition"),
        ("CBS", "cbs"),
        ("PERIODIC", "periodic"),
        ("RR", "rr"),
        ("PRIORITY_RESUME", "priority_resume"),
        ("PERIODIC_OVERRUN", "periodic_overrun"),
        ("CBS_WAKE", "cbs_wake"),
        ("SCHED", "scheduler"),
    ]
    .iter()
    .find(|(feature, _)| env::var_os(format!("CARGO_FEATURE_{feature}_BENCH")).is_some())
    .map_or("boot", |(_, profile)| *profile);
    println!(
        r#"cargo::rustc-check-cfg=cfg(jnox_bench, values("boot", "scheduler", "rr", "periodic", "cbs", "partition", "smp", "mutex", "multilevel", "amc", "proportional", "vruntime", "eevdf", "eevdf_wake", "eevdf_dynamic", "hierarchy", "power", "extension", "aperiodic", "deadline", "batch", "coop", "priority_resume", "periodic_overrun", "cbs_wake"))"#
    );
    let board = match env::var("JNOX_BOARD") {
        Ok(board) => board,
        Err(env::VarError::NotPresent) => "virt".into(),
        Err(error) => panic!("invalid JNOX_BOARD: {error}"),
    };
    println!("cargo::rustc-check-cfg=cfg(jnox_sched_app_trace)");
    println!(r#"cargo::rustc-check-cfg=cfg(jnox_sched_app_trace_mode, values("disabled", "active", "saturate"))"#);
    if let Some(mode) = selector("JNOX_SCHED_APP_TRACE") {
        assert!(matches!(mode.as_str(), "disabled" | "active" | "saturate"),
                "invalid JNOX_SCHED_APP_TRACE");
        assert!(board == "virt" && legacy_bench == "boot" && profile.as_deref() == Some("multilevel")
                && app.as_deref() == Some("mlfq-wake"),
                "JNOX_SCHED_APP_TRACE requires ordinary virt/multilevel/mlfq-wake");
        println!("cargo::rustc-cfg=jnox_sched_app_trace");
        println!(r#"cargo::rustc-cfg=jnox_sched_app_trace_mode="{mode}""#);
    }
    let table_p = env::var_os("CARGO_FEATURE_ORDINARY_PARTITION_P").is_some();
    let table_q = env::var_os("CARGO_FEATURE_ORDINARY_PARTITION_Q").is_some();
    println!("cargo::rustc-check-cfg=cfg(jnox_ordinary_partition)");
    // Ordinary table selectors take effect only when no legacy bench owns the vectors.
    let bench = if legacy_bench == "boot" && (table_p || table_q) {
        assert!(table_p != table_q, "select exactly one ordinary partition table");
        assert!(board == "virt" && profile.is_none() && app.is_none(),
            "ordinary partition requires virt with JNOX_PROFILE and JNOX_APP unset");
        println!("cargo::rustc-cfg=jnox_ordinary_partition");
        "partition"
    } else {
        legacy_bench
    };
    // The winning backend owns its selector validation. A shadowed partition
    // feature cannot select diagnostic code or reject a higher-ranked bench.
    if bench == "partition" && env::var_os("CARGO_FEATURE_PARTITION_LEGACY_DIAG").is_some() {
        let allowed = ["CARGO_FEATURE_PARTITION_BENCH", "CARGO_FEATURE_PARTITION_LEGACY_DIAG",
                       "CARGO_FEATURE_PARTITION_LEGACY_DIAG_NEGATIVE"];
        assert!(board == "virt" && profile.is_none() && app.is_none()
            && env::vars_os().filter_map(|(key, _)| key.into_string().ok())
                .filter(|key| key.starts_with("CARGO_FEATURE_")).all(|key| allowed.contains(&key.as_str())),
            "legacy partition diagnostic requires standalone virt assembly partition fixture");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_partition_notice)");
    println!("cargo::rustc-check-cfg=cfg(jnox_partition_notice_long)");
    if let Some(mode) = selector("JNOX_PARTITION_NOTICE") {
        assert!(legacy_bench == "boot" && bench == "partition" && table_p != table_q,
            "JNOX_PARTITION_NOTICE requires an effective ordinary partition P or Q on virt");
        assert!(matches!(mode.as_str(), "short" | "long"),
            "JNOX_PARTITION_NOTICE must be short or long");
        println!("cargo::rustc-cfg=jnox_partition_notice");
        if mode == "long" {
            println!("cargo::rustc-cfg=jnox_partition_notice_long");
        }
    }
    println!("cargo::rustc-cfg=jnox_bench=\"{bench}\"");
    println!("cargo::rustc-check-cfg=cfg(jnox_groups)");
    println!("cargo::rustc-check-cfg=cfg(jnox_groups_late)");
    println!("cargo::rustc-check-cfg=cfg(jnox_groups_recurring)");
    println!("cargo::rustc-check-cfg=cfg(jnox_pi4_witness)");
    println!("cargo::rustc-check-cfg=cfg(jnox_rr_handoff)");
    println!("cargo::rustc-check-cfg=cfg(jnox_rr_inner)");
    let handoff = selector("JNOX_RR_HANDOFF");
    let witness = selector("JNOX_PI4_WITNESS");
    let image_id = selector("JNOX_PI4_WITNESS_ID");
    if let Some(value) = handoff {
        assert!(matches!(value.as_str(), "1" | "2") && witness.as_deref() == Some("1") && app.as_deref() == Some("fixed-rr")
            && env::var("TARGET").as_deref() == Ok("aarch64-unknown-none")
            && selector("JNOX_ARCH").as_deref().unwrap_or("aarch64") == "aarch64",
            "JNOX_RR_HANDOFF=1 or 2 requires the AArch64 Pi 4 fixed RR witness");
        println!("cargo::rustc-cfg=jnox_rr_handoff");
        if value == "2" { println!("cargo::rustc-cfg=jnox_rr_inner"); }
    }
    if let Some(mode) = witness {
        assert!(mode == "1" && board == "pi4" && bench == "boot"
            && profile.as_deref() == Some("fixed") && trace.is_none()
            && matches!(app.as_deref(), Some("fixed-fifo" | "fixed-rr"))
            && env::vars_os().all(|(k,_)| !k.to_string_lossy().starts_with("CARGO_FEATURE_")),
            "JNOX_PI4_WITNESS=1 requires pi4 fixed FIFO/RR without features, cost or trace");
        let id = image_id.as_deref().and_then(|s| s.parse::<u64>().ok()).filter(|&v| v != 0)
            .expect("provide a nonzero decimal JNOX_PI4_WITNESS_ID for the capture manifest");
        println!("cargo::rustc-env=PI4_WITNESS_ID={id}");
        println!("cargo::rustc-cfg=jnox_pi4_witness");
    } else {
        assert!(image_id.is_none(), "JNOX_PI4_WITNESS_ID requires JNOX_PI4_WITNESS=1");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_fixed_cost)");
    if let Some(value) = selector("JNOX_FIXED_COST") {
        assert!(value == "1" && board == "virt" && profile.as_deref() == Some("fixed")
            && matches!(app.as_deref(), Some("fixed-fifo" | "fixed-rr")),
            "JNOX_FIXED_COST requires 1, virt and fixed FIFO/RR");
        println!("cargo::rustc-cfg=jnox_fixed_cost");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_ap)");
    println!("cargo::rustc-check-cfg=cfg(jnox_ap_late)");
    if let Some(value) = selector("JNOX_APERIODIC_LATE") {
        assert!(value == "1" && profile.as_deref() == Some("aperiodic"), "JNOX_APERIODIC_LATE=1 requires aperiodic profile");
        println!("cargo::rustc-cfg=jnox_ap_late");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_ordinary_deadline)");
    println!("cargo::rustc-check-cfg=cfg(jnox_deadline_trace)");
    println!("cargo::rustc-check-cfg=cfg(jnox_deadline_owner_cap)");
    println!("cargo::rustc-check-cfg=cfg(jnox_deadline_recurring)");
    let recurring = matches!(app.as_deref(), Some("ordinary-edf-recurring" | "ordinary-edf-recurring-refuse" | "ordinary-llf-recurring" | "ordinary-llf-recurring-refuse"));
    if recurring {
        println!("cargo::rustc-cfg=jnox_deadline_recurring");
    }
    let owner_cap = selector("JNOX_DEADLINE_OWNER_CAP");
    if let Some(value) = owner_cap.as_deref().or(if recurring { Some("4") } else { None }) {
        assert!(profile.as_deref() == Some("deadline")
            && (recurring || matches!(app.as_deref(), Some("ordinary-edf-supply" | "ordinary-llf-supply"))),
            "JNOX_DEADLINE_OWNER_CAP requires an ordinary finite supply profile");
        assert!(!value.is_empty() && value.bytes().all(|byte| byte.is_ascii_digit()),
            "owner cap must be an unsigned decimal integer");
        let ceiling: u64 = value.parse().expect("owner cap exceeds u64");
        println!("cargo::rustc-env=JNOX_OWNER_CEILING={ceiling}");
        println!("cargo::rustc-cfg=jnox_deadline_owner_cap");
    }
    if let Some(value) = selector("JNOX_DEADLINE_TRACE") {
        assert!(value == "1" && profile.as_deref() == Some("deadline"), "JNOX_DEADLINE_TRACE=1 requires ordinary deadline profile");
        println!("cargo::rustc-cfg=jnox_deadline_trace");
    }
    println!(r#"cargo::rustc-check-cfg=cfg(jnox_app, values("ordinary-edf", "ordinary-llf", "ordinary-llf-overload", "ordinary-edf-overrun", "ordinary-edf-supply", "ordinary-llf-supply", "ordinary-edf-supply-refuse", "ordinary-llf-supply-refuse", "ordinary-edf-recurring", "ordinary-edf-recurring-refuse", "ordinary-llf-recurring", "ordinary-llf-recurring-refuse"))"#);
    println!("cargo::rustc-check-cfg=cfg(jnox_weighted)");
    println!("cargo::rustc-check-cfg=cfg(jnox_weighted_wake)");
    println!("cargo::rustc-check-cfg=cfg(jnox_weighted_trace)");
    if let Some(value) = selector("JNOX_WEIGHTED_TRACE") {
        assert!(value == "1" && profile.as_deref() == Some("weighted"));
        println!("cargo::rustc-cfg=jnox_weighted_trace");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_ordinary_prop)");
    println!(r#"cargo::rustc-check-cfg=cfg(jnox_prop_case, values("lottery1","lottery2","stride","stride-delay","lottery-miss","lottery-window1","lottery-window2","lottery-window-tight"))"#);
    println!("cargo::rustc-check-cfg=cfg(jnox_pi4_smp)");
    println!("cargo::rustc-check-cfg=cfg(jnox_ordinary_mutex)");
    println!("cargo::rustc-check-cfg=cfg(jnox_mutex_fifo)");
    println!("cargo::rustc-check-cfg=cfg(jnox_mutex_survivors)");
    println!("cargo::rustc-check-cfg=cfg(jnox_mutex_chain)");
    println!("cargo::rustc-check-cfg=cfg(jnox_mutex_ceiling)");
    println!("cargo::rustc-check-cfg=cfg(jnox_mutex_anchor)");
    println!("cargo::rustc-check-cfg=cfg(jnox_mutex_return)");
    println!("cargo::rustc-check-cfg=cfg(jnox_mutex_stages)");
    if let Some(anchor) = selector("JNOX_MUTEX_ANCHOR") {
        assert!(profile.as_deref() == Some("mutex") && board == "virt" && bench == "boot"
            && matches!(app.as_deref(), Some("ordinary-pi" | "ordinary-ceiling"))
            && trace.is_none() && scenario.is_none(),
            "JNOX_MUTEX_ANCHOR requires the ordinary virt mutex PI or ceiling app");
        match anchor.as_str() {
            "rust-prepared" => {},
            "rust-stages" => println!("cargo::rustc-cfg=jnox_mutex_stages"),
            "selected-return" => println!("cargo::rustc-cfg=jnox_mutex_return"),
            _ => panic!("JNOX_MUTEX_ANCHOR requires rust-prepared, rust-stages or selected-return"),
        }
        println!("cargo::rustc-cfg=jnox_mutex_anchor");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_rust_amc)");
    println!("cargo::rustc-check-cfg=cfg(jnox_pi4_migration)");
    println!("cargo::rustc-check-cfg=cfg(jnox_eevdf_app)");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_el0)");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_process)");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_peer)");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_peer2)");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_fixed)");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_weighted)");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_edf)");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_periodic)");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_cbs)");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_multilevel)");
    let peer2_image = selector("JNOX_NATIVE_PEER2_ELF");
    let peer2_hash = selector("JNOX_NATIVE_PEER2_ELF_SHA256");
    let policy = selector("JNOX_NATIVE_POLICY");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_sync_ipc)");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_mailbox_ipc)");
    let ipc_routes = selector("JNOX_NATIVE_IPC_ROUTES");
    let mailbox_routes = selector("JNOX_NATIVE_MAILBOX_ROUTES");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_capability_ipc)");
    let cap_grants = selector("JNOX_NATIVE_CAP_GRANTS");
    let cap_routes = selector("JNOX_NATIVE_CAP_ROUTES");
    let capabilities = cap_grants.is_some() || cap_routes.is_some();
    println!("cargo::rustc-check-cfg=cfg(jnox_native_notify_ipc)");
    let notify_routes = selector("JNOX_NATIVE_NOTIFY_ROUTES");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_loan_ipc)");
    let loan_route = selector("JNOX_NATIVE_LOAN_ROUTE");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_socket_service)");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_pubsub_service)");
    let pubsub = selector("JNOX_NATIVE_PUBSUB_SERVICE");
    let publish = selector("JNOX_NATIVE_PUBSUB_PUBLISH");
    let subscribe = selector("JNOX_NATIVE_PUBSUB_SUBSCRIBE");
    let topic_masks = match (pubsub.as_deref(), publish.as_deref(), subscribe.as_deref()) {
        (None, None, None) => None,
        (Some("3"), Some(p), Some(s)) => {
            assert!(ipc_routes.is_some() && board == "virt" && matches!(policy.as_deref(), Some("fifo" | "rr")),
                "pubsub requires explicit virt FIFO/RR synchronous IPC");
            for mask in [p, s] {
                assert!(mask.len() == 3 && mask.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c)),
                    "pubsub grants require three lowercase hexadecimal masks in PID order");
            }
            Some((p,s))
        }
        _ => panic!("pubsub requires service 3 and both canonical topic grant strings"),
    };
    let socket_service = selector("JNOX_NATIVE_SOCKET_SERVICE");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_net_service)");
    let net_service = selector("JNOX_NATIVE_NET_SERVICE");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_shared_fd)");
    let shared_fd = selector("JNOX_NATIVE_SHARED_FD");
    if let Some(net_service) = net_service.as_ref() {
        assert!(socket_service.as_ref() == Some(net_service),
            "network service must match the configured native socket service");
        println!("cargo::rustc-cfg=jnox_native_net_service");
    }
    assert!(socket_service.is_none() || ipc_routes.is_some(),
        "socket service requires explicit synchronous IPC routes");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_waitset)");
    if let Some(value) = selector("JNOX_NATIVE_WAITSET") {
        assert!(value == "1" && (mailbox_routes.is_some() || notify_routes.is_some()),
            "JNOX_NATIVE_WAITSET=1 requires mailbox or notification routes");
        println!("cargo::rustc-cfg=jnox_native_waitset");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_native_hierarchy)");
    println!("cargo::rerun-if-changed=build_native_hierarchy.rs");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_extension)");
    let extension = selector("JNOX_NATIVE_EXTENSION_PROGRAM");
    let extension_hash = selector("JNOX_NATIVE_EXTENSION_SHA256");
    assert_eq!(extension.is_some(), policy.as_deref() == Some("extension"), "extension policy requires a program");
    assert_eq!(extension_hash.is_some(), extension.is_some(), "extension requires a canonical digest");
    let hierarchy = selector("JNOX_NATIVE_HIERARCHY");
    assert_eq!(hierarchy.is_some(), policy.as_deref() == Some("hierarchy"),
        "hierarchy policy requires JNOX_NATIVE_HIERARCHY exclusively");
    let priorities = selector("JNOX_NATIVE_PRIORITIES");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_weighted_continuous)");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_weighted_notify)");
    let continuous = selector("JNOX_NATIVE_WEIGHTED_CONTINUOUS");
    let notify = selector("JNOX_NATIVE_WEIGHTED_NOTIFY");
    if let Some(value) = continuous.as_deref() {
        assert!(value == "1" && board == "virt" && policy.as_deref() == Some("weighted"),
            "continuous leases require native weighted scheduling on virt");
        println!("cargo::rustc-cfg=jnox_native_weighted_continuous");
    }
    let notification = if let Some(raw) = notify.as_deref() {
        assert!(continuous.is_some(), "weighted notification requires continuous leases");
        let (mode, count) = raw.split_once(':').expect("expected closures:N or wakes:N");
        assert!(matches!(mode, "closures" | "wakes") && !count.is_empty()
            && count.bytes().all(|b| b.is_ascii_digit()), "invalid weighted notification");
        let count: u64 = count.parse().expect("notification count exceeds u64");
        assert!(count > 0, "notification count must be positive");
        println!("cargo::rustc-cfg=jnox_native_weighted_notify");
        (mode, count)
    } else {
        ("none", 0)
    };
    println!("cargo::rustc-check-cfg=cfg(jnox_native_proportional)");
    let seed = selector("JNOX_NATIVE_LOTTERY_SEED");
    let lottery_window = selector("JNOX_NATIVE_LOTTERY_WINDOW");
    let lottery_floors = selector("JNOX_NATIVE_LOTTERY_FLOORS");
    assert_eq!(seed.is_some(), policy.as_deref() == Some("lottery"), "only lottery requires a seed");
    assert_eq!(lottery_window.is_some(), lottery_floors.is_some(), "supply window and floors together");
    assert!(lottery_window.is_none() || seed.is_some(), "window requires lottery");
    let lottery = [seed.as_deref(), lottery_window.as_deref(), lottery_floors.as_deref()];
    let weights = selector("JNOX_NATIVE_WEIGHTS");
    let periodic = selector("JNOX_NATIVE_PERIODIC");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_partition)");
    let partition = selector("JNOX_NATIVE_PARTITION_WINDOWS");
    assert_eq!(partition.is_some(), policy.as_deref() == Some("partition"),
        "partition policy requires JNOX_NATIVE_PARTITION_WINDOWS exclusively");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_aperiodic)");
    let slot_ms = selector("JNOX_NATIVE_SERVER_SLOT_MS");
    let budget = selector("JNOX_NATIVE_SERVER_BUDGET");
    let credits = selector("JNOX_NATIVE_SERVER_CREDITS");
    let server = matches!(policy.as_deref(), Some("polling" | "deferrable" | "sporadic"));
    assert_eq!(slot_ms.is_some(), server, "server policies require slot milliseconds exclusively");
    assert_eq!(budget.is_some(), server, "server policies require quota and period exclusively");
    assert_eq!(credits.is_some(), policy.as_deref() == Some("sporadic"), "only sporadic requires credits");
    let server_settings = server.then(|| {
        let ms = decimal_number(slot_ms.as_deref().unwrap());
        let (q, p) = parse_budget_tuple(budget.as_deref().unwrap());
        assert!(ms > 0 && ms.checked_mul(u64::from(p)).is_some(), "invalid server period in milliseconds");
        let cap = credits.as_deref().map(|s| {
            let cap = decimal_number(s);
            assert!((1..=8).contains(&cap), "sporadic credits must be in 1..8");
            cap
        }).unwrap_or(0);
        (ms, q, p, cap)
    });
    let classes = selector("JNOX_NATIVE_CLASSES");
    let allotments = selector("JNOX_NATIVE_ALLOTMENT_TICKS");
    let boost = selector("JNOX_NATIVE_BOOST_TICKS");
    let multilevel = [classes.as_deref(), allotments.as_deref(), boost.as_deref()];
    let reservations = selector("JNOX_NATIVE_RESERVATIONS");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_batch)");
    let batch = selector("JNOX_NATIVE_BATCH_JOBS");
    assert_eq!(batch.is_some(), matches!(policy.as_deref(), Some("sjf" | "srtf" | "hrrn")),
        "native batch policies require JNOX_NATIVE_BATCH_JOBS exclusively");
    let edf_jobs = selector("JNOX_NATIVE_EDF_JOBS");
    let quantum = selector("JNOX_NATIVE_QUANTUM_TICKS");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_amc)");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_peer3)");
    let amc = selector("JNOX_NATIVE_AMC_MANIFEST");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_amc_clock_page)");
    if let Some(setting) = selector("JNOX_AMC_CLOCK_PAGE") {
        assert!(setting == "1" && amc.is_some() && policy.as_deref() == Some("amc"),
                "JNOX_AMC_CLOCK_PAGE requires value 1 and native AMC");
        println!("cargo::rustc-cfg=jnox_native_amc_clock_page");
    }
    let amc_sha = selector("JNOX_NATIVE_AMC_SHA256");
    assert_eq!(amc.is_some(), policy.as_deref() == Some("amc"), "AMC requires a canonical manifest exclusively");
    assert_eq!(amc.is_some(), amc_sha.is_some(), "AMC requires a canonical digest");
    let peer3_image = selector("JNOX_NATIVE_PEER3_ELF");
    let peer3_hash = selector("JNOX_NATIVE_PEER3_ELF_SHA256");
    assert!(net_service.is_none() || peer3_image.is_none(), "native net service supports at most three processes");
    assert_eq!(peer3_image.is_some(), peer3_hash.is_some(), "third peer requires digest");
    assert!(topic_masks.is_none() || peer3_image.is_some(), "pubsub requires four process slots");
    let four_fixed = board == "virt" && matches!(policy.as_deref(), Some("fifo" | "rr"));
    assert!(peer3_image.is_none() || (peer2_image.is_some() && (amc.is_some() || four_fixed)),
        "third peer requires AMC or ordinary virt FIFO/RR");
    let peer4_image = selector("JNOX_NATIVE_PEER4_ELF");
    let peer4_hash = selector("JNOX_NATIVE_PEER4_ELF_SHA256");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_peer4)");
    assert_eq!(peer4_image.is_some(), peer4_hash.is_some(), "fourth peer requires digest");
    let peer_image = selector("JNOX_NATIVE_PEER_ELF");
    let peer_hash = selector("JNOX_NATIVE_PEER_ELF_SHA256");
    let net_standby = selector("JNOX_NATIVE_NET_STANDBY");
    let spare = match net_standby.as_deref() {
        None => None,
        Some(slot) => {
            let present = match slot {
                "0" => true,
                "1" => peer_image.is_some(),
                "2" => peer2_image.is_some(),
                _ => false,
            };
            assert!(net_service.is_some() && Some(slot) != net_service.as_deref() && present,
                "network standby requires a distinct packaged slot and network service");
            slot.parse::<usize>().ok()
        }
    };
    std::fs::write(std::path::Path::new(&env::var("OUT_DIR").unwrap()).join("native_net_standby.rs"),
        format!("const STANDBY: Option<usize> = {spare:?};\n")).unwrap();
    assert_eq!(peer_image.is_some(), peer_hash.is_some(), "peer ELF requires its digest");
    assert_eq!(peer2_image.is_some(), peer2_hash.is_some(), "second peer requires its digest");
    assert!(peer2_image.is_none() || peer_image.is_some(), "missing first peer");
    if multilevel.iter().any(Option::is_some) || peer_image.is_some() || policy.is_some() || priorities.is_some() || weights.is_some() || edf_jobs.is_some() || periodic.is_some() || reservations.is_some() || quantum.is_some() {
        assert!(profile.as_deref() == Some("native") && app.as_deref() == Some("process"),
            "native peers and scheduling require ordinary native process packaging");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_native_threads)");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_thread_rr)");
    let threads = selector("JNOX_NATIVE_THREADS");
    if let Some(value) = shared_fd.as_deref() {
        assert!(value == "1" && profile.as_deref() == Some("native") && board == "virt"
                && matches!(policy.as_deref(), Some("fifo" | "rr")) && threads.is_none()
                && socket_service.is_some() && net_service.is_none() && ipc_routes.is_some(),
                "JNOX_NATIVE_SHARED_FD=1 requires ordinary virt FIFO/RR processes and a local socket broker with routed clients");
        println!("cargo::rustc-cfg=jnox_native_shared_fd");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_native_display)");
    let display_service = selector("JNOX_NATIVE_DISPLAY_SERVICE");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_pointer_tablet)");
    if let Some(value) = selector("JNOX_NATIVE_POINTER_TABLET") {
        assert!(value == "1" && display_service.is_some(), "tablet requires a native display service");
        println!("cargo::rustc-cfg=jnox_native_pointer_tablet");
    }
    let uart_rx_irq = selector("JNOX_NATIVE_UART_RX_IRQ");
    let uart_standby = selector("JNOX_NATIVE_UART_RX_STANDBY");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_uart_rx_standby)");
    if let Some(slot) = uart_standby.as_deref() {
        assert!(slot == "2" && uart_rx_irq.as_deref() == Some("1") && display_service.as_deref() == Some("0")
            && peer2_image.is_some() && peer3_image.is_none(),
            "UART standby 2 requires IRQ mode, owner 0 and exactly three processes");
        assert!(ipc_routes.is_none() && mailbox_routes.is_none() && notify_routes.is_none()
            && !capabilities && loan_route.is_none() && socket_service.is_none() && topic_masks.is_none(),
            "UART standby excludes IPC routes, endpoints and services");
        println!("cargo::rustc-cfg=jnox_native_uart_rx_standby");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_native_display_standby)");
    let display_standby = selector("JNOX_NATIVE_DISPLAY_STANDBY");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_display_five_active)");
    let active = selector("JNOX_NATIVE_DISPLAY_FIVE_ACTIVE");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_xwayland_standby)");
    let spare = selector("JNOX_NATIVE_XWAYLAND_STANDBY");
    assert_eq!(peer4_image.is_some(), display_standby.is_some() || active.is_some() || spare.is_some(),
        "select a display profile for the fourth peer");
    if let Some(slot) = spare.as_deref() {
        assert!(slot == "5" && active.is_none() && display_standby.is_none() && display_service.as_deref() == Some("0")
                && socket_service.as_deref() == Some("3") && shared_fd.as_deref() == Some("1")
                && peer_image.is_some() && peer2_image.is_some() && peer3_image.is_some()
                && uart_rx_irq.is_none() && mailbox_routes.is_none() && notify_routes.is_none()
                && loan_route.is_none() && !capabilities && selector("JNOX_NATIVE_PIPES").is_none(),
            "invalid six-role Xwayland standby profile");
        println!("cargo::rustc-cfg=jnox_native_xwayland_standby");
    }
    if let Some(value) = active.as_deref() {
        assert!(value == "1" && display_standby.is_none() && display_service.as_deref() == Some("0")
            && socket_service.as_deref() == Some("3") && peer3_image.is_some() && shared_fd.as_deref() == Some("1")
            && uart_rx_irq.is_none() && mailbox_routes.is_none() && notify_routes.is_none()
            && loan_route.is_none() && !capabilities, "invalid five-active display profile");
        println!("cargo::rustc-cfg=jnox_native_display_five_active");
    }
    if let Some(slot) = display_standby.as_deref() {
        assert!(slot == "2" && display_service.as_deref() == Some("0") && socket_service.as_deref() == Some("3")
            && peer3_image.is_some() && shared_fd.as_deref() == Some("1") && uart_rx_irq.is_none()
            && mailbox_routes.is_none() && notify_routes.is_none() && loan_route.is_none() && !capabilities,
            "display standby requires owner 0, standby 2, local broker 3 and shared descriptors");
        println!("cargo::rustc-cfg=jnox_native_display_standby");
    }
    let display_broker = socket_service.as_deref() == Some("3");
    if display_broker {
        assert!(peer3_image.is_some() && display_service.as_deref() == Some("0") && topic_masks.is_none(),
            "socket broker 3 requires four ordinary virt FIFO processes with display owner 0");
    }
    if let Some(slot) = display_service.as_deref() {
        let small_package = peer2_image.is_none() && (slot == "0" || (slot == "1" && peer_image.is_some()));
        assert!(profile.as_deref() == Some("native") && app.as_deref() == Some("process")
            && board == "virt" && policy.as_deref() == Some("fifo") && threads.is_none()
            && (small_package || display_broker || uart_standby.is_some()),
            "display service requires an ordinary virt FIFO owner in one or two slots, or owner 0 with UART standby 2 or socket broker 3");
        println!("cargo::rustc-cfg=jnox_native_display");
        println!("cargo::rustc-env=JNOX_PACKAGED_DISPLAY_SLOT={slot}");
    }
    assert!(peer3_image.is_none() || threads.is_none(), "third peer requires ordinary processes");
    if capabilities || ipc_routes.is_some() || mailbox_routes.is_some() || notify_routes.is_some() || loan_route.is_some() {
        assert!(profile.as_deref() == Some("native") && app.as_deref() == Some("process")
            && board == "virt" && threads.is_none() && peer_image.is_some()
            && matches!(policy.as_deref(), Some("fifo" | "rr")),
            "IPC routes require ordinary FIFO/RR processes on virt");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_native_pipe_ipc)");
    let pipes = selector("JNOX_NATIVE_PIPES");
    assert!(uart_standby.is_none() || pipes.is_none(), "UART standby excludes pipe descriptors");
    let fifo_grants = selector("JNOX_NATIVE_FIFO_GRANTS");
    let pipe_links = selector("JNOX_NATIVE_PIPE_LINKS");
    let pipe_config = if let Some(value) = pipes {
        assert!(value == "1" && board == "virt" && threads.is_none()
            && profile.as_deref() == Some("native") && app.as_deref() == Some("process")
            && matches!(policy.as_deref(), Some("fifo" | "rr")), "pipes require ordinary virt FIFO/RR processes");
        assert!(peer3_image.is_none(), "native pipes support at most three processes");
        let slots = 1 + usize::from(peer_image.is_some()) + usize::from(peer2_image.is_some());
        Some(native_pipe_config(slots, fifo_grants.as_deref(), pipe_links.as_deref()))
    } else {
        assert!(fifo_grants.is_none() && pipe_links.is_none(), "pipe grants and links require JNOX_NATIVE_PIPES=1");
        None
    };
    println!("cargo::rustc-check-cfg=cfg(jnox_native_shell)");
    let children = selector("JNOX_NATIVE_EXEC_CHILDREN");
    let rom = selector("JNOX_NATIVE_ROM_IMAGE");
    let rom_hash = selector("JNOX_NATIVE_ROM_SHA256");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_uart_rx_irq)");
    if let Some(mode) = uart_rx_irq {
        assert!(mode == "1" && display_service.is_some() && children.is_none()
            && rom.is_none() && rom_hash.is_none(),
            "JNOX_NATIVE_UART_RX_IRQ=1 requires an ordinary virt FIFO display service");
        println!("cargo::rustc-cfg=jnox_native_uart_rx_irq");
    }
    assert!((display_standby.is_none() && active.is_none() && spare.is_none()) || (children.is_none() && rom.is_none() && rom_hash.is_none()),
        "display standby requires ordinary native processes");
    let has_shell_children = children.is_some();
    let pipe_config = match (children, rom, rom_hash) {
        (None, None, None) => pipe_config,
        (Some(children), Some(file), Some(hash)) => {
            let mut constants = pipe_config.expect("native shell requires JNOX_NATIVE_PIPES=1");
            assert!(peer_image.is_some() && peer2_image.is_some(), "native shell needs exactly two child ELFs");
            constants.push_str(&native_shell_config(&children, &file, &hash));
            println!("cargo::rustc-cfg=jnox_native_shell");
            Some(constants)
        }
        _ => panic!("native shell requires child names, ROM image and ROM SHA-256 together"),
    };
    let thread_rr = threads.is_some() && policy.as_deref() == Some("rr");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_thread_fixed)");
    let thread_roles = selector("JNOX_NATIVE_THREAD_PRIORITIES");
    assert_eq!(thread_roles.is_some(), threads.as_deref() == Some("4"),
        "four thread slots require JNOX_NATIVE_THREAD_PRIORITIES exclusively");
    let thread_priorities = thread_roles.map(|roles| {
        let values: Vec<u8> = roles.split(',').map(|field| {
            assert!(!field.is_empty() && field.bytes().all(|b| b.is_ascii_digit()), "invalid thread priority");
            let priority = field.parse::<u8>().expect("thread priority exceeds u8");
            assert!((1..=31).contains(&priority), "thread priority outside 1..31");
            priority
        }).collect();
        <[u8; 4]>::try_from(values).expect("expected four thread priorities")
    });
    if let Some(capacity) = threads.as_deref() {
        assert!(board == "virt" && profile.as_deref() == Some("native")
            && app.as_deref() == Some("process") && peer_image.is_none(),
            "native threads require one ordinary virt process");
        match capacity {
            "2" => assert!(policy.is_none() || thread_rr, "two threads require cooperative or RR scheduling"),
            "4" => {
                assert!(matches!(policy.as_deref(), Some("fifo" | "rr")), "four threads require FIFO or RR");
                println!("cargo::rustc-cfg=jnox_native_thread_fixed");
            }
            _ => panic!("unsupported thread capacity"),
        }
        println!("cargo::rustc-cfg=jnox_native_threads");
    }
    let service_image = selector("JNOX_NATIVE_DEADLINE_SERVICE_ELF");
    let service_hash = selector("JNOX_NATIVE_DEADLINE_SERVICE_ELF_SHA256");
    let service_cells = selector("JNOX_NATIVE_DEADLINE_SERVICE_CELLS");
    let switch_cap = selector("JNOX_NATIVE_DEADLINE_SWITCH_CAP");
    let mut service_mask = 0u16;
    let mut cap = 0u64;
    if service_image.is_some() || service_hash.is_some() || service_cells.is_some() || switch_cap.is_some() {
        assert!(profile.as_deref() == Some("native") && app.as_deref() == Some("process")
            && matches!(policy.as_deref(), Some("edf" | "llf")) && peer_image.is_some() && peer2_image.is_none()
            && service_image.is_some() && service_hash.is_some(), "deadline service requires two ordinary deadline jobs and its own ELF/hash");
        let mut previous = None;
        for field in service_cells.as_deref().expect("missing deadline service calendar").split(',') {
            assert!(!field.is_empty() && field.bytes().all(|c| c.is_ascii_digit()), "invalid deadline service cell");
            let cell: u8 = field.parse().expect("invalid service cell");
            assert!(cell < 16 && previous.is_none_or(|v| v < cell), "service cells must increase within 0..15");
            previous = Some(cell);
            service_mask |= 1u16 << cell;
        }
        let value = switch_cap.as_deref().expect("missing deadline switch cap");
        assert!(!value.is_empty() && value.bytes().all(|c| c.is_ascii_digit()), "invalid deadline switch cap");
        cap = value.parse().expect("deadline switch cap exceeds u64");
        assert!(cap > 0, "deadline switch cap must be positive");
    }
    let native_argv = [0, 1, 2, 3, 4, 5].map(|slot| selector(&format!("JNOX_NATIVE_ARGV{slot}_HEX")));
    assert!(amc.is_none() || native_argv.iter().all(Option::is_none), "declare AMC arguments in its manifest");
    let native_environ = [0, 1, 2, 3, 4, 5].map(|slot| selector(&format!("JNOX_NATIVE_ENV{slot}_HEX")));
    if spare.is_some() {
        assert!(native_argv[1] == native_argv[5] && native_environ[1] == native_environ[5],
            "Xwayland standby must start with the same arguments and environment");
    }
    for (slot, (args, environment)) in native_argv.iter().zip(&native_environ).enumerate() {
        if environment.is_some() {
            assert!(amc.is_none(), "slot {slot}: explicit AMC environment is unsupported");
            assert!(!has_shell_children || slot == 0, "slot {slot}: dynamic shell child environment is unsupported");
        }
        if args.is_some() || environment.is_some() {
            assert!(profile.as_deref() == Some("native") && app.as_deref() == Some("process"),
                "slot {slot}: arguments require an ordinary native application");
            assert!(slot == 0 || (slot == 1 && peer_image.is_some()) || (slot == 2 && peer2_image.is_some())
                || (slot == 3 && peer3_image.is_some()) || (slot == 4 && peer4_image.is_some()) || (slot == 5 && spare.is_some()),
                "slot {slot}: arguments supplied without an ELF");
        }
    }
    let native_image = selector("JNOX_NATIVE_ELF");
    assert!(native_environ.iter().all(Option::is_none) || native_image.is_some(), "native environment requires an explicit native image");
    let native_hash = selector("JNOX_NATIVE_ELF_SHA256");
    let account = selector("JNOX_NATIVE_SERVICE_ACCOUNT");
    let fixed_process = profile.as_deref() == Some("native") && native_image.is_some()
        && matches!(policy.as_deref(), Some("fifo" | "rr")) && threads.is_none();
    assert!(account.is_none() || fixed_process, "service account requires packaged FIFO/RR processes");
    if fixed_process {
        let account = account.as_deref().unwrap_or("65534:65534");
        let (uid, gid) = account.split_once(':').expect("expected service UID:GID");
        let id = |s: &str| {
            assert!(!s.is_empty() && s.bytes().all(|c| c.is_ascii_digit()), "expected numeric service ID");
            let value: u16 = s.parse().expect("service ID exceeds u16");
            assert!((1..=65534).contains(&value), "service ID must be in 1..65534");
            value
        };
        let out = std::path::PathBuf::from(env::var_os("OUT_DIR").unwrap());
        std::fs::write(out.join("native_service_account.rs"), format!("({}, {})", id(uid), id(gid)))
            .expect("write trusted package service account");
    }
    let utc_seed = selector("JNOX_NATIVE_BOOT_UTC_SECONDS").map(|text| {
        assert!(board == "virt" && native_image.is_some() && threads.is_none() &&
                matches!(policy.as_deref(), Some("fifo" | "rr")), "UTC seed requires ordinary virt FIFO/RR");
        text.parse::<i64>().expect("UTC seed must be signed 64-bit POSIX seconds")
    });
    std::fs::write(std::path::Path::new(&env::var("OUT_DIR").unwrap()).join("native_boot_utc.rs"),
                   format!("const BOOT_UTC_SECONDS: Option<i64> = {utc_seed:?};\n")).unwrap();
    if let Some(node) = selector("JNOX_NATIVE_NODENAME") {
        let bytes = node.as_bytes();
        assert!(native_image.is_some() && threads.is_none() && matches!(policy.as_deref(), Some("fifo" | "rr")) &&
                (1..=63).contains(&bytes.len()) && bytes[0].is_ascii_alphanumeric() &&
                bytes[bytes.len()-1].is_ascii_alphanumeric() &&
                bytes.iter().all(|c| c.is_ascii_alphanumeric() || *c == b'-'),
                "native nodename requires a packaged FIFO/RR kernel and one ASCII node label");
        println!("cargo::rustc-env=JNOX_NATIVE_NODENAME={node}");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_native_console_write)");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_tmpfs)");
    println!("cargo::rustc-check-cfg=cfg(jnox_native_x11_writer_handoff)");
    let x11_successor = selector("JNOX_NATIVE_X11_WRITER_SUCCESSOR");
    assert!(spare.is_none() || x11_successor.as_deref() == Some("5"), "standby needs acknowledgement for slot 5");
    assert!(x11_successor.is_none() || env::var_os("JNOX_NATIVE_TMPFS_GRANTS").is_some(),
        "X11 writer handoff requires tmpfs grants");
    if let Some(grants) = selector("JNOX_NATIVE_TMPFS_GRANTS") {
        let broker: usize = socket_service.as_deref().expect("tmpfs requires socket broker").parse().unwrap();
        let routes = ipc_routes.as_deref().unwrap_or("");
        let count = 1 + [peer_image.is_some(), peer2_image.is_some(), peer3_image.is_some(), peer4_image.is_some()]
            .into_iter().filter(|present| *present).count() + usize::from(spare.is_some());
        assert!(native_image.is_some() && board == "virt" && matches!(policy.as_deref(), Some("fifo" | "rr"))
                && threads.is_none() && net_service.is_none() && grants.len() == (if spare.is_some() { 6 } else { 5 }) && grants.bytes().any(|g| g != b'0')
                && grants.bytes().filter(|g| *g == b'3').count() <= 1
                && grants.bytes().enumerate().all(|(slot, g)| g == b'0' ||
                    (matches!(g, b'1' | b'2' | b'3') && slot < count && slot != broker &&
                     routes.split(',').any(|r| r == format!("{slot}:{broker}")))),
                "invalid native tmpfs package grants");
        if let Some(slot) = x11_successor.as_deref() {
            let successor: usize = slot.parse().expect("invalid X11 writer successor slot");
            let primary = grants.bytes().position(|g| g == b'3').expect("X11 writer handoff needs an initial writer");
            let carrier = count == 3 && display_service.is_none();
            let resident = spare.is_some() && count == 6 && grants == "030000" && successor == 5;
            assert!(slot.len() == 1 && (carrier || resident) && successor < count && successor != broker
                    && grants.as_bytes()[successor] == b'0' && !has_shell_children
                    && shared_fd.as_deref() == Some("1")
                    && routes.split(',').any(|r| r == format!("{successor}:{broker}")),
                "X11 writer handoff requires the three-role local broker, a distinct routed ungranted successor and shared descriptors");
            println!("cargo::rustc-cfg=jnox_native_x11_writer_handoff");
            println!("cargo::rustc-env=JNOX_NATIVE_X11_WRITER_PRIMARY={primary}");
            println!("cargo::rustc-env=JNOX_NATIVE_X11_WRITER_SUCCESSOR={slot}");
        }
        println!("cargo::rustc-cfg=jnox_native_tmpfs");
        println!("cargo::rustc-env=JNOX_NATIVE_TMPFS_GRANTS={grants}");
    }
    if let Some(writers) = selector("JNOX_NATIVE_CONSOLE_WRITERS") {
        let last = if active.is_some() || spare.is_some() { b'4' } else { b'3' };
        assert!(native_image.is_some() && !writers.is_empty() && writers.len() <= usize::from(last - b'0' + 1) &&
                writers.bytes().all(|b| (b'0'..=last).contains(&b)),
                "native console requires explicit slots within the profile");
        println!("cargo::rustc-cfg=jnox_native_console_write");
        println!("cargo::rustc-env=JNOX_NATIVE_CONSOLE_WRITERS={writers}");
    }
    if profile.as_deref() != Some("native") {
        assert!(native_image.is_none() && native_hash.is_none(),
            "native ELF packaging variables require JNOX_PROFILE=native");
    }
    let migration_app = matches!(app.as_deref(),
        Some("migration-global" | "migration-partitioned" | "migration-clustered"));
    let stream_feature = env::var_os("CARGO_FEATURE_PI4_STREAM_V1").is_some();
    let migration_stream = stream_feature && board == "pi4" && profile.as_deref() == Some("smp")
        && migration_app;
    if stream_feature && !migration_stream {
        assert!(board == "virt" && bench == "coop" && profile.is_none() && app.is_none()
            && all_package_features_enabled(),
            "pi4-stream-v1 requires a Pi 4 SMP migration application");
    }
    let source_rtc = selector("JNOX_NATIVE_LINUX_SOURCE_RTC");
    let source_net = selector("JNOX_NATIVE_LINUX_SOURCE_NET");
    let packet_queues = selector("JNOX_NATIVE_LINUX_PACKET_QUEUES");
    let rx_source = selector("JNOX_NATIVE_LINUX_SOURCE_NET_RX");
    let packet_io = selector("JNOX_NATIVE_LINUX_NET_PACKETS");
    println!("cargo::rustc-check-cfg=cfg(jnox_linux_source_net_rx_poll)");
    let rx_poll = selector("JNOX_NATIVE_LINUX_SOURCE_NET_RX_POLL");
    println!("cargo::rustc-check-cfg=cfg(jnox_linux_source_net_rx_irq)");
    let rx_irq = selector("JNOX_NATIVE_LINUX_SOURCE_NET_RX_IRQ");
    println!("cargo::rustc-check-cfg=cfg(jnox_linux_source_net_restart)");
    let restart = selector("JNOX_NATIVE_LINUX_SOURCE_NET_RESTART");
    println!("cargo::rustc-check-cfg=cfg(jnox_linux_source_net_restart_pending_test)");
    if let Some(test) = selector("JNOX_NATIVE_LINUX_SOURCE_NET_RESTART_PENDING_TEST") {
        assert!(test == "1" && restart.as_deref() == Some("1"),
            "pending-retirement test requires the native Linux-source net restart profile");
        println!("cargo::rustc-cfg=jnox_linux_source_net_restart_pending_test");
    }
    if let Some(value) = restart.as_deref() {
        assert!(value == "1" && rx_irq.as_deref() == Some("1")
            && peer_image.is_some() && peer2_image.is_some() && peer3_image.is_none(),
            "native Linux-source net restart requires the IRQ profile, one survivor and one spare");
        println!("cargo::rustc-cfg=jnox_linux_source_net_restart");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_linux_source_net_rx_irq_rearm_test)");
    let rearm_test = selector("JNOX_NATIVE_LINUX_SOURCE_NET_RX_IRQ_REARM_TEST");
    println!("cargo::rustc-check-cfg=cfg(jnox_linux_source_net_lifecycle)");
    if let Some(value) = selector("JNOX_NATIVE_LINUX_SOURCE_NET_LIFECYCLE") {
        assert!(value == "1" && rx_irq.as_deref() == Some("1") && restart.is_none() && rearm_test.is_none(),
            "native Linux-source lifecycle requires the ordinary two-process IRQ profile");
        println!("cargo::rustc-cfg=jnox_linux_source_net_lifecycle");
    }
    if let Some(test) = rearm_test {
        assert!(test == "1" && rx_irq.as_deref() == Some("1") && restart.is_none(),
            "native RX IRQ rearm test requires the IRQ grant profile");
        println!("cargo::rustc-cfg=jnox_linux_source_net_rx_irq_rearm_test");
    }
    if let Some(value) = rx_irq {
        assert!(value == "1" && rx_poll.as_deref() == Some("1"),
            "native Linux-source RX IRQ requires the poll grant profile");
        println!("cargo::rustc-cfg=jnox_linux_source_net_rx_irq");
    }
    if let Some(value) = rx_poll {
        assert!(value == "1" && rx_source.as_deref() == Some("1"),
            "native Linux-source RX polling requires the RX grant profile");
        println!("cargo::rustc-cfg=jnox_linux_source_net_rx_poll");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_linux_source_net_rx)");
    if let Some(value) = rx_source.as_deref() {
        let links = if restart.is_some() { "0:3:1:3,1:4:0:4,2:3:1:5,1:6:2:4" } else { "0:3:1:3,1:4:0:4" };
        assert!(value == "1" && packet_io.as_deref() == Some("1") && pipe_config.is_some()
            && fifo_grants.is_none() && pipe_links.as_deref() == Some(links),
            "native Linux-source RX requires packet I/O and only the fixed consumer and reply pipes");
        println!("cargo::rustc-cfg=jnox_linux_source_net_rx");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_linux_net_packets)");
    if let Some(value) = packet_io {
        assert!(value == "1" && packet_queues.as_deref() == Some("1"),
            "native packet I/O requires the Linux source net queue profile");
        println!("cargo::rustc-cfg=jnox_linux_net_packets");
    }
    println!("cargo::rustc-check-cfg=cfg(jnox_linux_packet_queues)");
    if let Some(value) = packet_queues {
        assert!(value == "1" && source_net.as_deref() == Some("1") && source_rtc.is_none(),
            "native packet queues require the Linux source net driver profile");
        println!("cargo::rustc-cfg=jnox_linux_packet_queues");
    }
    for (env_key, cfg, selection) in [
        ("JNOX_NATIVE_LINUX_SOURCE_RTC", "jnox_linux_source_rtc", source_rtc),
        ("JNOX_NATIVE_LINUX_SOURCE_NET", "jnox_linux_source_net", source_net),
    ] {
        println!("cargo::rustc-check-cfg=cfg({cfg})");
        let Some(value) = selection else { continue };
        assert!(value == "1" && board == "virt" && profile.as_deref() == Some("native")
            && app.as_deref() == Some("process") && policy.as_deref() == Some("fifo")
            && priorities.is_some() && peer_image.is_some() && peer2_image.is_some() == restart.is_some()
            && peer3_image.is_none(), "{env_key} requires the packaged native virt FIFO processes");
        for (key, _) in env::vars_os() {
            let key = key.to_string_lossy();
            assert!(!key.starts_with("JNOX_") || key.as_ref() == env_key
                || (env_key == "JNOX_NATIVE_LINUX_SOURCE_NET"
                    && matches!(key.as_ref(), "JNOX_NATIVE_LINUX_PACKET_QUEUES" | "JNOX_NATIVE_LINUX_NET_PACKETS"))
                || (env_key == "JNOX_NATIVE_LINUX_SOURCE_NET" && rx_source.is_some()
                    && matches!(key.as_ref(), "JNOX_NATIVE_LINUX_SOURCE_NET_RX" | "JNOX_NATIVE_LINUX_SOURCE_NET_RX_POLL"
                        | "JNOX_NATIVE_LINUX_SOURCE_NET_RX_IRQ" | "JNOX_NATIVE_LINUX_SOURCE_NET_RX_IRQ_REARM_TEST"
                        | "JNOX_NATIVE_LINUX_SOURCE_NET_LIFECYCLE" | "JNOX_NATIVE_PIPES" | "JNOX_NATIVE_PIPE_LINKS"))
                || (env_key == "JNOX_NATIVE_LINUX_SOURCE_NET" && restart.is_some()
                    && matches!(key.as_ref(), "JNOX_NATIVE_LINUX_SOURCE_NET_RESTART" | "JNOX_NATIVE_LINUX_SOURCE_NET_RESTART_PENDING_TEST"
                        | "JNOX_NATIVE_PEER2_ELF"
                        | "JNOX_NATIVE_PEER2_ELF_SHA256" | "JNOX_NATIVE_ARGV2_HEX"))
                || matches!(key.as_ref(),
                "JNOX_ARCH" | "JNOX_BOARD" | "JNOX_PROFILE" | "JNOX_APP"
                | "JNOX_NATIVE_ELF" | "JNOX_NATIVE_ELF_SHA256" | "JNOX_NATIVE_PEER_ELF"
                | "JNOX_NATIVE_PEER_ELF_SHA256" | "JNOX_NATIVE_POLICY" | "JNOX_NATIVE_PRIORITIES"
                | "JNOX_NATIVE_ARGV0_HEX" | "JNOX_NATIVE_ARGV1_HEX" | "JNOX_NATIVE_SERVICE_ACCOUNT"),
                "{env_key} conflicts with {key}");
        }
        println!("cargo::rustc-cfg={cfg}");
    }
    let pi4_native_fixed = board == "pi4" && profile.as_deref() == Some("native")
        && app.as_deref() == Some("process") && peer_image.is_some() && peer2_image.is_none()
        && matches!(policy.as_deref(), Some("fifo" | "rr"));
    match profile.as_deref() {
        Some("task-policy") => {
            assert!(board == "virt", "task-policy requires virt");
            for (key, _) in env::vars_os() {
                let key = key.to_string_lossy();
                assert!(!key.starts_with("CARGO_FEATURE_") && (!key.starts_with("JNOX_")
                    || matches!(key.as_ref(), "JNOX_BOARD" | "JNOX_ARCH" | "JNOX_PROFILE"
                        | "JNOX_TASK_POLICY_BIN" | "JNOX_TASK_POLICY_SHA256")),
                    "task-policy conflicts with {key}");
            }
            build_task_policy::configure(task_bin.as_deref().expect("task-policy needs binary"),
                                         task_hash.as_deref().expect("task-policy needs digest"));
        }
        Some("native") => {
            assert!((board == "virt" || pi4_native_fixed) && matches!(app.as_deref(), Some("startup-probe" | "process"))
                && bench == "boot" && trace.is_none() && scenario.is_none()
                && !env::vars_os().any(|(key, _)| key.to_string_lossy().starts_with("CARGO_FEATURE_")),
                "native requires virt or two Pi fixed processes and no benchmark features");
            if app.as_deref() == Some("process") {
                println!("cargo::rustc-cfg=jnox_native_process");
            }
            let peer2_image = peer2_image.or(service_image);
            let peer2_hash = peer2_hash.or(service_hash);
            let slots = 1 + usize::from(peer_image.is_some()) + usize::from(peer2_image.is_some()) + usize::from(peer3_image.is_some()) + usize::from(peer4_image.is_some()) + usize::from(spare.is_some());
            if let (Some(program), Some(hash)) = (extension, extension_hash) {
                assert_eq!(slots, 3, "extension requires three ordinary applications");
                build_native_extension::configure(&program, &hash);
            }
            write_native_schedule(slots, policy.as_deref(), priorities.as_deref(), weights.as_deref(), quantum.as_deref(), edf_jobs.as_deref(), periodic.as_deref(), reservations.as_deref(), multilevel, &native_argv, &native_environ, thread_rr, active.is_some(), service_mask, cap, partition.as_deref(), server_settings, notification, hierarchy.as_deref(), thread_priorities, lottery, batch.as_deref(), amc.as_deref().zip(amc_sha.as_deref()), [ipc_routes.as_deref(), mailbox_routes.as_deref(), notify_routes.as_deref()], loan_route.as_deref(), pipe_config.as_deref(), socket_service.as_deref(), topic_masks, [cap_grants.as_deref(), cap_routes.as_deref()]);
            package_native_image(native_image.as_deref().expect("missing JNOX_NATIVE_ELF"),
                native_hash.as_deref().expect("missing JNOX_NATIVE_ELF_SHA256"),
                "native_user.elf", "JNOX_PACKAGED_ELF_SHA256");
            if let (Some(source), Some(hash)) = (peer_image.as_deref(), peer_hash.as_deref()) {
                package_native_image(source, hash, "native_peer.elf", "JNOX_PACKAGED_PEER_SHA256");
                println!("cargo::rustc-cfg=jnox_native_peer");
            }
            if let (Some(source), Some(hash)) = (peer2_image.as_deref(), peer2_hash.as_deref()) {
                package_native_image(source, hash, "native_peer2.elf", "JNOX_PACKAGED_PEER2_SHA256");
                println!("cargo::rustc-cfg=jnox_native_peer2");
            }
            if let (Some(source), Some(hash)) = (peer3_image.as_deref(), peer3_hash.as_deref()) {
                package_native_image(source, hash, "native_peer3.elf", "JNOX_PACKAGED_PEER3_SHA256");
                println!("cargo::rustc-cfg=jnox_native_peer3");
            }
            if let (Some(source), Some(hash)) = (peer4_image.as_deref(), peer4_hash.as_deref()) {
                package_native_image(source, hash, "native_peer4.elf", "JNOX_PACKAGED_PEER4_SHA256");
                println!("cargo::rustc-cfg=jnox_native_peer4");
            }
            println!("cargo::rustc-cfg=jnox_native_el0");
        }
        Some("eevdf") => {
            assert!(board == "virt" && bench == "boot" && app.as_deref() == Some("telemetry")
                && trace.is_none() && scenario.is_none()
                && !env::vars_os().any(|(key, _)| key.to_string_lossy().starts_with("CARGO_FEATURE_")),
                "ordinary EEVDF requires virt, telemetry and no benchmark features");
            println!("cargo::rustc-cfg=jnox_eevdf_app");
        }
        Some("amc") => {
            let name = app.as_deref().unwrap_or("");
            assert!(board == "virt" && bench == "boot" && trace.is_none() && scenario.is_none()
                && !env::vars_os().any(|(key, _)| key.to_string_lossy().starts_with("CARGO_FEATURE_"))
                && matches!(name, "exact-lo" | "exact-hi" | "over-hi" | "stagger-idle"),
                "ordinary AMC requires virt, exact-lo/exact-hi/over-hi/stagger-idle and no benchmark features");
            println!("cargo::rustc-cfg=jnox_rust_amc");
            println!("cargo::rustc-env=JNOX_AMC_APP={name}");
        }
        Some("smp") => {
            let selected = app.as_deref().unwrap_or("");
            assert!(board == "pi4" && (selected == "directed-wake" || migration_app)
                && bench == "boot" && trace.is_none() && scenario.is_none()
                && env::vars_os().all(|(key, _)| !key.to_string_lossy().starts_with("CARGO_FEATURE_")
                    || (migration_stream && key == "CARGO_FEATURE_PI4_STREAM_V1")),
                "directed-wake requires Pi 4, smp profile and no other benchmark or runtime selector");
            println!("cargo::rustc-cfg=jnox_pi4_smp");
            if selected != "directed-wake" {
                println!("cargo::rustc-cfg=jnox_pi4_migration");
                println!("cargo::rustc-env=JNOX_MIGRATION_APP={selected}");
            }
        }
        Some("mutex") => {
            assert!(board == "virt" && bench == "boot" && trace.is_none() && scenario.is_none(),
                "ordinary mutex requires virt, no benchmark, trace or control case");
            assert!(matches!(app.as_deref(), Some("ordinary-pi" | "ordinary-ceiling" | "ordinary-fifo" | "ordinary-chain" | "ordinary-survivors")),
                "ordinary mutex requires ordinary-pi, ordinary-ceiling, ordinary-fifo, ordinary-chain or ordinary-survivors");
            println!("cargo::rustc-cfg=jnox_ordinary_mutex");
            if app.as_deref() == Some("ordinary-fifo") {
                println!("cargo::rustc-cfg=jnox_mutex_fifo");
            } else if app.as_deref() == Some("ordinary-survivors") {
                assert!(!env::vars_os().any(|(key, _)| key.to_string_lossy().starts_with("CARGO_FEATURE_")),
                    "ordinary-survivors requires no benchmark or diagnostic features");
                println!("cargo::rustc-cfg=jnox_mutex_survivors");
            } else if app.as_deref() == Some("ordinary-chain") {
                println!("cargo::rustc-cfg=jnox_mutex_chain");
            } else if app.as_deref() == Some("ordinary-ceiling") {
                println!("cargo::rustc-cfg=jnox_mutex_ceiling");
            }
        }
        Some("proportional") => {
            assert!(scenario.is_none(), "JNOX_CONTROL_CASE must be unset for JNOX_PROFILE=proportional");
            assert!(board == "virt" && bench == "boot", "ordinary proportional requires virt and no benchmark features");
            let case = app.as_deref().unwrap_or("");
            assert!(matches!(case,"lottery1"|"lottery2"|"stride"|"stride-delay"|"lottery-miss"|"lottery-window1"|"lottery-window2"|"lottery-window-tight"),
                    "ordinary proportional requires an explicit lottery, stride or diagnostic app");
            println!("cargo::rustc-cfg=jnox_ordinary_prop");
            println!("cargo::rustc-cfg=jnox_prop_case=\"{case}\"");
        }
        Some("aperiodic") => {
            assert!(board == "virt" && bench == "boot", "ordinary aperiodic requires virt without benchmarks");
            let name = app.as_deref().expect("aperiodic profile requires JNOX_APP");
            assert!(matches!(name, "a-ps" | "a-ds" | "a-ss1" | "a-ss2" | "b-ps" | "b-ds" | "b-ss1" | "b-ss2"), "invalid aperiodic application");
            println!("cargo::rustc-cfg=jnox_ap");
            println!("cargo::rustc-env=JNOX_AP_APP={name}");
        }
        Some("deadline") => {
            assert!(bench == "boot" && board == "virt", "ordinary deadline requires virt without benchmark features");
            match app.as_deref() {
                Some(name @ ("ordinary-edf" | "ordinary-llf" | "ordinary-llf-overload" | "ordinary-edf-overrun" | "ordinary-edf-supply" | "ordinary-llf-supply" | "ordinary-edf-supply-refuse" | "ordinary-llf-supply-refuse" | "ordinary-edf-recurring" | "ordinary-edf-recurring-refuse" | "ordinary-llf-recurring" | "ordinary-llf-recurring-refuse")) => {
                    println!("cargo::rustc-cfg=jnox_ordinary_deadline");
                    println!("cargo::rustc-cfg=jnox_app=\"{name}\"");
                }
                _ => panic!("deadline requires an ordinary EDF/LLF application"),
            }
        }
        Some("weighted") => {
            assert!(board == "virt" && bench == "boot" && scenario.is_none());
            assert!(matches!(app.as_deref(), Some("weighted-share" | "weighted-wake")));
            println!("cargo::rustc-cfg=jnox_weighted");
            if app.as_deref() == Some("weighted-wake") {
                println!("cargo::rustc-cfg=jnox_weighted_wake");
            }
        }
        Some("groups") => {
            assert!(board == "virt" && bench == "boot" && matches!(app.as_deref(),
                    Some("ordinary-groups" | "ordinary-groups-late" | "ordinary-groups-recurring")),
                    "groups requires virt, a supported ordinary group application, and no benchmark");
            println!("cargo::rustc-cfg=jnox_groups");
            if app.as_deref() == Some("ordinary-groups-late") { println!("cargo::rustc-cfg=jnox_groups_late"); }
            if app.as_deref() == Some("ordinary-groups-recurring") { println!("cargo::rustc-cfg=jnox_groups_recurring"); }
        }
        Some("multilevel") => {
            assert!(bench == "boot" && board == "virt", "multilevel requires virt without bench features");
            match app.as_deref() {
                Some(name @ ("mlq" | "mlfq" | "mlq-blocked" | "mlq-exited" | "mlq-saturated" | "mlfq-delayed" | "mlq-admit" | "mlq-refuse" | "mlfq-wake" | "mlfq-wake-refuse")) => {
                    if name.starts_with("mlfq-wake") { println!("cargo::rustc-cfg=jnox_mlfq_wake"); }
                    if matches!(name, "mlq-admit" | "mlq-refuse") { println!("cargo::rustc-cfg=jnox_mlq_admission"); }
                    if name.contains('-') { println!("cargo::rustc-cfg=jnox_multilevel_limits"); }
                    println!("cargo::rustc-cfg=jnox_multilevel");
                    println!("cargo::rustc-cfg=jnox_app=\"{name}\"");
                }
                _ => panic!("multilevel requires a supported MLQ or MLFQ application"),
            }
        }
        Some("fixed") => {
            assert!(bench == "boot", "JNOX_PROFILE=fixed conflicts with bench features");
            if board == "pi4" {
                assert!(
                    matches!(app.as_deref(), Some("fixed-fifo" | "fixed-rr")),
                    "JNOX_BOARD=pi4 fixed profile supports fixed-fifo or fixed-rr only"
                );
                assert!(trace.is_none(), "Pi 4 fixed runtime requires JNOX_FIXED_TRACE unset");
            }
            match app.as_deref() {
                Some(name @ ("fixed-fifo" | "fixed-rr" | "fixed-empty" | "fixed-delayed" | "fixed-ties" | "fixed-late" | "coop-events" | "coop-single" | "coop-bounded")) => {
                    if name.starts_with("coop-") {
                        assert!(trace.is_none(), "ordinary cooperative service requires JNOX_FIXED_TRACE unset");
                    }
                    println!("cargo::rustc-cfg=jnox_fixed");
                    println!("cargo::rustc-cfg=jnox_app=\"{name}\"");
                }
                _ => panic!("JNOX_PROFILE=fixed requires JNOX_APP=fixed-fifo, fixed-rr, fixed-empty, fixed-delayed, fixed-ties, fixed-late, coop-events, coop-single, or coop-bounded"),
            }
        }
        Some("batch") => {
            assert!(board == "virt" && bench == "boot", "ordinary batch requires virt and no bench features");
            match app.as_deref() {
                Some(name @ ("batch-sjf" | "batch-srtf" | "batch-hrrn")) => {
                    println!("cargo::rustc-cfg=jnox_batch");
                    println!("cargo::rustc-cfg=jnox_app=\"{name}\"");
                }
                _ => panic!("batch profile requires batch-sjf, batch-srtf or batch-hrrn"),
            }
        }
        Some("periodic") => {
            assert!(board == "virt" && bench == "boot" && trace.is_none());
            assert!(matches!(app.as_deref(), Some("control-rm" | "control-dm")));
            let case = scenario.as_deref().unwrap_or("loss");
            assert!(matches!(case, "handoff-healthy" | "handoff-loss" | "healthy" | "loss" | "late" | "demand" | "worst" | "tie" | "early-command" | "expired-command" | "no-command" | "missing-permit" | "invalid" | "silence" | "saturation" | "recovery" | "old-generation"));
            println!("cargo::rustc-env=JNOX_BUILT_CONTROL_CASE={case}");
            println!("cargo::rustc-cfg=jnox_control");
            println!("cargo::rustc-cfg=jnox_control_case=\"{case}\"");
            if app.as_deref() == Some("control-dm") {
                println!("cargo::rustc-cfg=jnox_control_dm");
            }
        }
        Some(other) => panic!("unknown JNOX_PROFILE {other:?}; expected fixed, batch, groups, weighted, eevdf, multilevel, periodic, aperiodic, native or deadline"),
        None => assert!(app.is_none(), "JNOX_APP requires JNOX_PROFILE=fixed, batch, groups, weighted, eevdf, multilevel, periodic, aperiodic, native or deadline"),
    }
    let script = match board.as_str() {
        "virt" => "link.ld",
        "pi4" => {
            // EDF and FIFO also select the scheduler backend. Check the Cargo
            // feature set itself to keep the Pi profile strictly fixed-priority.
            assert!(
                env::vars_os()
                    .filter_map(|(key, _)| key.into_string().ok())
                    .filter(|key| key.starts_with("CARGO_FEATURE_"))
                    .all(|key| matches!(key.as_str(), "CARGO_FEATURE_SCHED_BENCH"
                        | "CARGO_FEATURE_ORDINARY_PARTITION_P" | "CARGO_FEATURE_ORDINARY_PARTITION_Q")
                        || (migration_stream && key == "CARGO_FEATURE_PI4_STREAM_V1")),
                "JNOX_BOARD=pi4 supports serial boot, sched-bench, or uninstrumented fixed FIFO/RR"
            );
            println!("cargo::rustc-cfg=jnox_pi4");
            if pi4_native_fixed { "pi4-native.ld" } else { "pi4.ld" }
        }
        _ => panic!("unknown JNOX_BOARD {board:?}; expected virt or pi4"),
    };
    println!("cargo::rerun-if-changed={script}");
    println!(
        "cargo::rustc-link-arg=-T{}/{script}",
        env!("CARGO_MANIFEST_DIR")
    );
}

fn validate_architecture() {
    const TARGET: &str = include_str!("../arch/aarch64/target");
    if let Some(arch) = selector("JNOX_ARCH") {
        assert!(arch == "aarch64", "unsupported JNOX_ARCH {arch:?}; expected aarch64");
    }
    // Cargo always supplies TARGET. Standalone selector checks can omit it.
    if let Some(target) = selector("TARGET") {
        let expected = TARGET.trim_end();
        assert!(target == expected, "aarch64 requires TARGET={expected}, got {target:?}");
    }
}

fn parse_batch_job(value: &str) -> (u64, u64) {
    let (offset, estimate) = value.split_once(',').expect("batch job requires offset,estimate");
    let parse = |s: &str| {
        assert!(!s.is_empty() && s.bytes().all(|b| b.is_ascii_digit()), "invalid batch job decimal");
        let ticks = s.parse::<u64>().expect("batch ticks exceed u64");
        assert!(ticks <= i64::MAX as u64, "batch ticks exceed i64::MAX");
        ticks
    };
    let job = (parse(offset), parse(estimate));
    assert!(job.1 > 0, "batch estimate must be positive");
    job
}

fn parse_native_tuple(value: &str) -> (u64, u64, u64) {
    let mut fields = value.split(',');
    let mut next = || {
        let field = fields.next().expect("native scheduling tuple requires three integers");
        assert!(!field.is_empty() && field.bytes().all(|c| c.is_ascii_digit()), "invalid scheduling tuple number");
        field.parse::<u64>().expect("scheduling tuple number exceeds u64")
    };
    let job = (next(), next(), next());
    assert!(fields.next().is_none(), "extra scheduling tuple fields");
    job
}

fn parse_deadline_job(value: &str) -> (u64, u64, u64) {
    let job = parse_native_tuple(value);
    assert!(job.0 < job.1 && job.1 <= 16 && job.2 > 0, "invalid finite deadline job");
    job
}

fn parse_budget_tuple(value: &str) -> (u32, u32) {
    let (quota, period) = value.split_once(',').expect("budget requires quota,period");
    let parse = |field: &str| {
        assert!(!field.is_empty() && field.bytes().all(|c| c.is_ascii_digit()), "invalid budget number");
        field.parse::<u32>().expect("budget number exceeds u32")
    };
    let (quota, period) = (parse(quota), parse(period));
    assert!(quota > 0 && quota <= period, "budget requires 0 < quota <= period");
    (quota, period)
}

fn decimal_number(field: &str) -> u64 {
    assert!(!field.is_empty() && field.bytes().all(|c| c.is_ascii_digit()), "expected unsigned decimal digits");
    field.parse().expect("decimal setting exceeds u64")
}

fn multilevel_duration(field: &str) -> u64 {
    let value = decimal_number(field);
    assert!((1..=i64::MAX as u64).contains(&value), "duration must be in 1..=i64::MAX");
    value
}

// Hex wire: u8 count, then (u16 little-endian byte length, UTF-8 payload) per extra.
fn native_env_literals(slot: usize, hex: &str, argv: Option<&str>) -> String {
    if hex.is_empty() { return "&[]".to_owned(); }
    assert!(hex.len() <= 2 * native_env::MAX_BYTES && hex.len() % 2 == 0
        && hex.bytes().all(|b| b.is_ascii_hexdigit()), "slot {slot}: malformed environment hex");
    let raw: Vec<u8> = (0..hex.len()).step_by(2)
        .map(|i| u8::from_str_radix(&hex[i..i+2], 16).unwrap()).collect();
    let payload = raw.strip_suffix(&[0]).expect("environment needs a final NUL");
    let entries: Vec<_> = payload.split(|&b| b == 0).collect();
    let args = native_extra_values(slot, argv);
    assert!(args.len() + entries.len() <= native_env::MAX_COUNT &&
        args.iter().map(|arg| arg.len() + 1).sum::<usize>() + raw.len() <= native_env::MAX_BYTES,
        "slot {slot}: combined argv/environment limit exceeded");
    assert!(native_env::valid(&entries), "slot {slot}: invalid or duplicate NAME=VALUE");
    format!("&[{}]", entries.iter().map(|v| format!("&{v:?}")).collect::<Vec<_>>().join(", "))
}

fn native_extra_literals(slot: usize, encoded: Option<&str>) -> String {
    let values = native_extra_values(slot, encoded);
    format!("&[{}]", values.iter().map(|v| format!("&{v:?}")).collect::<Vec<_>>().join(", "))
}

fn native_extra_values(slot: usize, encoded: Option<&str>) -> Vec<Vec<u8>> {
    let Some(encoded) = encoded else { return Vec::new() };
    const MAX_COUNT: usize = native_env::MAX_COUNT;
    const MAX_BYTES: usize = native_env::MAX_BYTES;
    // Two length bytes per item, one of which replaces its budgeted NUL.
    const MAX_HEX: usize = 2 * (1 + MAX_BYTES + MAX_COUNT);
    assert!(!encoded.is_empty() && encoded.len() <= MAX_HEX && encoded.len() % 2 == 0,
        "slot {slot}: invalid argument vector hex length (up to {MAX_HEX} digits)");
    assert!(encoded.bytes().all(|c| c.is_ascii_hexdigit()), "slot {slot}: invalid hex digit");
    let raw: Vec<u8> = (0..encoded.len()).step_by(2)
        .map(|i| u8::from_str_radix(&encoded[i..i + 2], 16).unwrap()).collect();
    let count = usize::from(raw[0]);
    assert!(count <= MAX_COUNT, "slot {slot}: at most {MAX_COUNT} extra arguments");
    let mut rest = &raw[1..];
    let mut used = 0;
    let mut literals = Vec::with_capacity(count);
    for _ in 0..count {
        assert!(rest.len() >= 2, "slot {slot}: missing argument length");
        let size = usize::from(u16::from_le_bytes([rest[0], rest[1]]));
        rest = &rest[2..];
        assert!(rest.len() >= size, "slot {slot}: truncated argument");
        let (value, tail) = rest.split_at(size);
        rest = tail;
        used += size + 1;
        assert!(used <= MAX_BYTES, "slot {slot}: arguments exceed {MAX_BYTES} bytes including NULs");
        assert!(!value.contains(&0), "slot {slot}: argument contains NUL");
        assert!(std::str::from_utf8(value).is_ok(), "slot {slot}: invalid UTF-8");
        literals.push(value.to_vec());
    }
    assert!(rest.is_empty(), "slot {slot}: trailing argument bytes");
    literals
}

// Canonical amc-v1 is ASCII LF-delimited. Each task is followed by one native
// argument-vector hex record per generation. Reset rows always follow all tasks.
fn amc_schedule(file: &str, expected: &str, startup: &mut [String]) -> String {
    use std::{fs, io::Read, path::{Path, PathBuf}, process::Command};
    const MAX_CELL: u64 = u64::MAX / 3_125_000;
    fn decimal(text: &str) -> u64 {
        assert!(!text.is_empty() && text.bytes().all(|b| b.is_ascii_digit())
            && (text == "0" || !text.starts_with('0')), "invalid canonical AMC decimal");
        text.parse().expect("AMC integer exceeds u64")
    }
    let input = Path::new(file).canonicalize().expect("locate AMC input");
    println!("cargo::rerun-if-changed={}", input.display());
    let mut raw = String::new();
    fs::File::open(input).unwrap().take(150_001).read_to_string(&mut raw).expect("read canonical AMC manifest");
    assert!(raw.len() <= 150_000 && raw.is_ascii() && raw.ends_with('\n'), "invalid AMC canonical size or encoding");
    let out = PathBuf::from(env::var_os("OUT_DIR").unwrap()).join("amc-v1.txt");
    fs::write(&out, &raw).expect("snapshot canonical AMC input");
    let result = Command::new("sha256sum").arg(out).output().expect("run sha256sum");
    assert!(result.status.success() && std::str::from_utf8(&result.stdout).unwrap().split_whitespace().next() == Some(expected),
        "canonical AMC SHA-256 mismatch");
    let mut lines = raw.split_terminator('\n');
    assert_eq!(lines.next(), Some("amc-v1"), "unknown AMC wire version");
    let mut tasks = Vec::new();
    let mut argument_tables = Vec::new();
    let mut resets = Vec::new();
    while let Some(line) = lines.next() {
        let fields: Vec<_> = line.split(' ').collect();
        match fields.as_slice() {
            ["task", tier, priority, clo, chi, deadline, period, offset, count] => {
                let slot = tasks.len();
                assert!(slot < startup.len() && resets.is_empty(), "invalid AMC task order/count");
                let hi = match *tier { "HI" => true, "LO" => false, _ => panic!("invalid tier") };
                let (priority, lo, high) = (decimal(priority), decimal(clo), decimal(chi));
                let (d, t, first, n) = (decimal(deadline), decimal(period), decimal(offset), decimal(count));
                assert!((1..=255).contains(&priority) && 0 < lo && lo <= high && high <= d && d <= t
                    && (hi || lo == high) && (1..=16).contains(&n), "invalid AMC descriptor");
                let last = (n-1).checked_mul(t).and_then(|v| first.checked_add(v)).and_then(|v| v.checked_add(d));
                assert!(last.is_some_and(|v| v <= MAX_CELL), "AMC deployment timeline overflow");
                tasks.push((hi, priority as u8, lo, high, d, t, first, n));
                let mut generations = Vec::new();
                for generation in 0..n {
                    let hex = lines.next().and_then(|line| line.strip_prefix("argv ")).expect("missing generation argv");
                    assert!(!hex.bytes().any(|b| b.is_ascii_uppercase()), "noncanonical argument hex");
                    let literal = native_extra_literals(slot, Some(hex));
                    if generation == 0 { startup[slot] = literal.clone(); }
                    generations.push(literal);
                }
                argument_tables.push(format!("&[{}]", generations.join(",")));
            }
            ["reset", cell, approval] => {
                let cell = decimal(cell);
                assert!(tasks.len() == startup.len() && resets.len() < 16 && cell <= MAX_CELL
                    && resets.last().is_none_or(|&(prev, _)| prev < cell), "invalid AMC reset sequence");
                let approved = match *approval { "0" => false, "1" => true, _ => panic!("invalid approval") };
                resets.push((cell, approved));
            }
            _ => panic!("invalid canonical AMC row"),
        }
    }
    assert_eq!(tasks.len(), startup.len(), "AMC slot descriptor count mismatch");
    format!("pub const NATIVE_AMC_TASKS: [(bool,u8,u64,u64,u64,u64,u64,u64); {}] = {tasks:?};\npub const NATIVE_AMC_RESETS: &[(u64,bool)] = &{resets:?};\npub const NATIVE_AMC_ARGV: &[&[&[&[u8]]]] = &[{}];\n", tasks.len(), argument_tables.join(","))
}

fn partition_windows(table: &str) -> Vec<(Option<usize>, u64)> {
    let mut windows = Vec::new();
    let mut frame_ms = 0u64;
    for window in table.split(',') {
        assert!(windows.len() < 16, "too many partition windows");
        let (owner, raw) = window.split_once(':').expect("expected owner:duration");
        let slot = match owner {
            "a" => Some(0),
            "b" => Some(1),
            "idle" => None,
            _ => panic!("unknown partition owner"),
        };
        assert!(!raw.is_empty() && raw.bytes().all(|b| b.is_ascii_digit()), "invalid duration");
        let ms: u64 = raw.parse().expect("duration exceeds u64");
        assert!(ms > 0, "duration must be positive");
        frame_ms = frame_ms.checked_add(ms).expect("partition frame exceeds u64 milliseconds");
        windows.push((slot, ms));
    }
    for owner in [Some(0), Some(1)] {
        assert!(windows.iter().any(|&(slot, _)| slot == owner), "partition requires both owners");
    }
    windows
}

fn forecast_lottery<const N: usize>(weights: &[u32], seed: u64, horizon: usize, width: usize, floors: &[u8]) {
    let input = proportional_policy::NativeWindowInput::<N> {
        weights: std::array::from_fn(|id| weights[id] as u8), seed, horizon, width,
        floors: floors.try_into().expect("one floor per owner"),
    };
    let report = input.analyze().expect("invalid lottery admission configuration");
    if let Some((start, owner, count)) = report.first_short {
        panic!("lottery interval [{start},{}) owner {owner}: count {count} < floor {}",
            start + width, floors[owner]);
    }
}

fn shell_basename(name: &str) -> bool {
    (1..=31).contains(&name.len()) && !matches!(name, "." | "..")
        && name.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'-'))
}

fn native_shell_config(children: &str, file: &str, hash: &str) -> String {
    use std::{fs, path::Path};
    let mut names = ["sh", "", ""];
    for child in children.split(',') {
        let (slot, name) = child.split_once(':').expect("expected slot:name");
        let i = match slot { "1" => 1, "2" => 2, _ => panic!("invalid child slot") };
        assert!(names[i].is_empty() && shell_basename(name) && !names.contains(&name),
            "duplicate or invalid child slot/name");
        names[i] = name;
    }
    assert!(names.iter().all(|name| !name.is_empty()), "missing child slot");
    let source = Path::new(file).canonicalize().expect("locate packaged ROM");
    assert!(source.is_file() && fs::metadata(&source).unwrap().len() == 8192, "expected 8192-byte ROM file");
    package_native_image(source.to_str().expect("ROM path must be UTF-8"), hash, "native_shell.rom",
        "JNOX_PACKAGED_ROM_SHA256");
    let output = Path::new(&env::var_os("OUT_DIR").unwrap()).join("native_shell.rom")
        .canonicalize().expect("locate immutable ROM snapshot");
    let bytes = fs::read(&output).expect("read immutable ROM snapshot");
    assert!(bytes.len() == 8192 && &bytes[..8] == b"JNOXROM1", "invalid ROM header");
    let word = |at| u32::from_le_bytes(bytes[at..at+4].try_into().unwrap()) as usize;
    let count = word(8);
    assert!(count <= 8 && bytes[12..16] == [0; 4], "invalid ROM file count or reserved bits");
    let mut offset = 400;
    let mut previous = "";
    for i in 0..count {
        let at = 16 + 48*i;
        let field = &bytes[at..at+32];
        let end = field.iter().position(|&b| b == 0).expect("unterminated ROM name");
        let name = std::str::from_utf8(&field[..end]).expect("invalid ROM name");
        assert!(shell_basename(name) && previous < name && field[end..].iter().all(|&b| b == 0),
            "invalid, duplicate or unsorted ROM filename");
        previous = name;
        let length = word(at+36);
        assert!(word(at+32) == offset && length <= bytes.len()-offset && bytes[at+40..at+48] == [0; 8],
            "invalid ROM file extent or reserved bits");
        offset += length;
    }
    assert!(bytes[16+48*count..400].iter().chain(&bytes[offset..]).all(|&b| b == 0),
        "nonzero unused ROM bytes");
    println!("cargo::rustc-env=JNOX_NATIVE_ROM_IMAGE={}", output.display());
    format!("pub const NATIVE_EXEC_NAMES: [&str; 3] = {names:?};\n")
}

fn pipe_fields<const N: usize>(row: &str) -> [usize; N] {
    let mut fields = row.split(':');
    let values = std::array::from_fn(|_| {
        let f = fields.next().expect("missing pipe field");
        assert!(!f.is_empty() && f.bytes().all(|b| b.is_ascii_digit()), "invalid pipe field");
        f.parse().expect("pipe field too large")
    });
    assert!(fields.next().is_none(), "extra pipe field");
    values
}

fn native_pipe_config(slots: usize, grants: Option<&str>, links: Option<&str>) -> String {
    let mut readers = vec![0u8; slots];
    let mut writers = vec![0u8; slots];
    for row in grants.into_iter().flat_map(|s| s.split(',')) {
        let [owner, read, write] = pipe_fields(row);
        assert!(owner < slots && read != 0 && write != 0 && (read | write) < (1 << slots), "invalid FIFO grant");
        assert!(readers[owner] == 0 && writers[owner] == 0, "duplicate FIFO owner");
        readers[owner] = read as u8;
        writers[owner] = write as u8;
    }
    let mut boot_links = Vec::new();
    let mut occupied = vec![[false; 11]; slots];
    for row in links.into_iter().flat_map(|s| s.split(',')) {
        assert!(boot_links.len() < 4, "at most four boot pipe links");
        let [writer, wfd, reader, rfd] = pipe_fields(row);
        for (slot, fd) in [(writer, wfd), (reader, rfd)] {
            assert!(slot < slots && fd <= 10 && !occupied[slot][fd], "unavailable boot pipe descriptor");
            assert!(occupied[slot].iter().filter(|&&used| used).count() < 8, "at most eight pipe descriptors per process");
            occupied[slot][fd] = true;
        }
        boot_links.push((writer, wfd, reader, rfd));
    }
    format!("pub const NATIVE_PIPE_READERS: [u8; {slots}] = {readers:?};\npub const NATIVE_PIPE_WRITERS: [u8; {slots}] = {writers:?};\npub const NATIVE_PIPE_LINKS: &[(usize, usize, usize, usize)] = &{boot_links:?};\n")
}

fn parse_ipc_route(pair: &str, slots: usize) -> [usize; 2] {
    let [caller, b':', server] = *pair.as_bytes() else {
        panic!("expected IPC route CALLER:SERVER");
    };
    assert!(caller.is_ascii_digit() && server.is_ascii_digit(), "invalid IPC slot");
    let caller = usize::from(caller - b'0');
    let server = usize::from(server - b'0');
    assert!(caller < slots && server < slots && caller != server, "invalid IPC endpoints");
    [caller, server]
}

fn write_native_schedule(slots: usize, policy: Option<&str>, priorities: Option<&str>, weights: Option<&str>, quantum: Option<&str>, edf_jobs: Option<&str>, periodic: Option<&str>, reservations: Option<&str>, multilevel: [Option<&str>; 3], argv: &[Option<String>], environ: &[Option<String>], thread_rr: bool, five_active: bool, service_mask: u16, switch_cap: u64, partition: Option<&str>, server_settings: Option<(u64, u32, u32, u64)>, notification: (&str, u64), hierarchy: Option<&str>, thread_priorities: Option<[u8; 4]>, lottery: [Option<&str>; 3], batch: Option<&str>, amc: Option<(&str, &str)>, ipc_grants: [Option<&str>; 3], loan_route: Option<&str>, pipe_config: Option<&str>, socket_service: Option<&str>, topic_masks: Option<(&str, &str)>, caps: [Option<&str>; 2]) {
    let batch_jobs = if let Some(raw) = batch {
        let jobs: Vec<_> = raw.split(';').map(parse_batch_job).collect();
        assert_eq!(jobs.len(), slots, "provide one batch tuple per slot");
        println!("cargo::rustc-cfg=jnox_native_batch");
        jobs
    } else {
        vec![(0, 0); slots]
    };
    if server_settings.is_some() {
        assert_eq!(slots, 2, "native servers require exactly two ordinary applications");
        println!("cargo::rustc-cfg=jnox_native_aperiodic");
    }
    let (slot_ms, quota, period, credits) = server_settings.unwrap_or_default();
    let (notify_mode, notify_count) = notification;
    let windows = if let Some(table) = partition {
        assert_eq!(slots, 2, "partition requires exactly two ordinary processes");
        println!("cargo::rustc-cfg=jnox_native_partition");
        partition_windows(table)
    } else {
        Vec::new()
    };
    let mode = policy.unwrap_or("cooperative");
    let slot_weights = if matches!(mode, "lottery" | "stride") {
        let list: Vec<u32> = weights.expect("proportional scheduling requires weights").split(',')
            .map(|field| {
                let value = decimal_number(field);
                assert!((1..=16).contains(&value), "proportional weights must be in 1..16");
                value as u32
            }).collect();
        assert_eq!(list.len(), slots, "supply one weight per slot");
        println!("cargo::rustc-cfg=jnox_native_proportional");
        list
    } else if mode == "weighted" {
        let values: Vec<u32> = weights.expect("weighted scheduling requires weights").split(',')
            .map(|value| value.parse().expect("weight must be a positive u32")).collect();
        assert_eq!(values.len(), slots, "supply one weight per slot");
        assert!(values.iter().all(|&value| value != 0), "weights must be positive");
        println!("cargo::rustc-cfg=jnox_native_weighted");
        values
    } else {
        assert!(weights.is_none(), "weights require weighted scheduling");
        vec![0; slots]
    };
    let [seed, window, floors] = lottery;
    let seed = seed.map(decimal_number).unwrap_or(0);
    let mut horizon = 0usize;
    let mut width = 0usize;
    let mut counts = vec![0u8; slots];
    if let (Some(window), Some(floors)) = (window, floors) {
        let (h, w) = window.split_once(',').expect("expected H,W");
        let (h, w) = (decimal_number(h), decimal_number(w));
        assert!(1 <= w && w <= h && h <= 64, "require 1 <= W <= H <= 64");
        (horizon, width) = (h as usize, w as usize);
        counts = floors.split(',').map(|v| u8::try_from(decimal_number(v)).expect("floor exceeds u8")).collect();
        assert!(counts.len() == slots && counts.iter().map(|&v| usize::from(v)).sum::<usize>() <= width,
            "supply one floor per slot summing to at most W");
        match slots {
            1 => forecast_lottery::<1>(&slot_weights, seed, horizon, width, &counts),
            2 => forecast_lottery::<2>(&slot_weights, seed, horizon, width, &counts),
            3 => forecast_lottery::<3>(&slot_weights, seed, horizon, width, &counts),
            _ => unreachable!(),
        }
    }
    let llf = mode == "llf";
    let jobs = if matches!(mode, "edf" | "llf") {
        let jobs: Vec<_> = edf_jobs.expect("EDF and LLF require job tuples").split(';').map(parse_deadline_job).collect();
        assert_eq!(jobs.len(), slots - usize::from(service_mask != 0), "supply one tuple per ordinary deadline job");
        println!("cargo::rustc-cfg=jnox_native_edf");
        jobs
    } else {
        assert!(edf_jobs.is_none(), "job tuples require EDF or LLF");
        vec![(0, 0, 0); slots]
    };
    let periods = if matches!(mode, "rm" | "dm") {
        let list: Vec<_> = periodic.expect("RM and DM require periodic tuples")
            .split(';').map(parse_native_tuple).collect();
        assert_eq!(list.len(), slots, "supply one periodic tuple per slot");
        assert!(list.iter().all(|&(_, period, deadline)| deadline > 0 && deadline <= period),
            "require 0 < relative deadline <= period");
        println!("cargo::rustc-cfg=jnox_native_periodic");
        list
    } else {
        assert!(periodic.is_none(), "periodic tuples require RM or DM");
        vec![(0, 0, 0); slots]
    };
    let servers = if mode == "cbs" {
        let list: Vec<_> = reservations.expect("CBS requires reservations")
            .split(';').map(parse_budget_tuple).collect();
        assert_eq!(list.len(), slots, "supply one CBS reservation per slot");
        println!("cargo::rustc-cfg=jnox_native_cbs");
        list
    } else {
        assert!(reservations.is_none(), "reservations require CBS");
        vec![(0, 0); slots]
    };
    let [class_arg, allotment_arg, boost_arg] = multilevel;
    let mut classes = vec![0u8; slots];
    let mut allotments = [0u64; 3];
    let mut boost = 0u64;
    assert!(class_arg.is_none() || mode == "mlq", "classes require MLQ");
    assert!((allotment_arg.is_none() && boost_arg.is_none()) || mode == "mlfq",
        "allotments and boost require MLFQ");
    if mode == "mlq" {
        classes = class_arg.expect("MLQ requires classes").split(',').map(|field| {
            u8::try_from(decimal_number(field)).expect("class must be 0..255")
        }).collect();
        assert_eq!(classes.len(), slots, "supply one MLQ class per slot");
    }
    if mode == "mlfq" {
        let values: Vec<_> = allotment_arg.expect("MLFQ requires allotments").split(',')
            .map(multilevel_duration).collect();
        allotments = values.try_into().expect("MLFQ requires three allotments");
        boost = multilevel_duration(boost_arg.expect("MLFQ requires boost period"));
    }
    if matches!(mode, "mlq" | "mlfq") {
        println!("cargo::rustc-cfg=jnox_native_multilevel");
    }
    let values = match policy {
        Some("fifo" | "rr") if thread_priorities.is_some() || thread_rr => {
            assert!(priorities.is_none(), "process priorities are incompatible with thread scheduling");
            if thread_rr {
                println!("cargo::rustc-cfg=jnox_native_thread_rr");
            }
            vec![0; slots]
        }
        Some("fifo" | "rr") => {
            let list: Vec<u8> = priorities.expect("fixed scheduling requires priorities").split(',')
                .map(|value| value.parse().expect("priority must be 0..255")).collect();
            assert_eq!(list.len(), slots, "supply one priority per slot");
            println!("cargo::rustc-cfg=jnox_native_fixed");
            list
        }
        Some("amc" | "sjf" | "srtf" | "hrrn" | "lottery" | "stride" | "weighted" | "edf" | "llf" | "rm" | "dm" | "cbs" | "mlq" | "mlfq" | "partition" | "polling" | "deferrable" | "sporadic" | "hierarchy" | "extension") | None => {
            assert!(priorities.is_none(), "priorities require an explicit fixed policy");
            vec![0; slots]
        }
        Some(other) => panic!("invalid native policy {other:?}"),
    };
    let ticks: u64 = if thread_rr || matches!(mode, "lottery" | "stride") {
        let raw = quantum.expect("quantum ticks required");
        assert!(!raw.is_empty() && raw.bytes().all(|b| b.is_ascii_digit()), "expected unsigned decimal quantum");
        let value = raw.parse().expect("expected unsigned decimal quantum");
        assert!((1..=i64::MAX as u64).contains(&value), "quantum must be in 1..=i64::MAX");
        value
    } else if mode == "mlq" {
        multilevel_duration(quantum.expect("MLQ requires quantum ticks"))
    } else if matches!(mode, "rr" | "weighted") {
        let value = quantum.expect("RR and weighted scheduling require quantum ticks").parse().expect("invalid quantum ticks");
        assert!((1..=i64::MAX as u64).contains(&value), "quantum ticks must be in 1..=i64::MAX");
        value
    } else {
        assert!(quantum.is_none(), "quantum ticks require RR, weighted scheduling or MLQ");
        0
    };
    let mut extras: Vec<_> = argv[..slots].iter().enumerate()
        .map(|(slot, value)| native_extra_literals(slot, value.as_deref())).collect();
    if service_mask != 0 {
        // Only the package calendar can supply slot 2's argv[1].
        let calendar = (0..16).filter(|&k| service_mask & (1 << k) != 0)
            .map(|k| k.to_string()).collect::<Vec<_>>().join(",");
        extras[2] = format!("&[&{:?}]", calendar.as_bytes());
    }
    let job_count = jobs.len();
    let amc_constants = amc.map(|(file, hash)| amc_schedule(file, hash, &mut extras));
    if let Some((publish, subscribe)) = topic_masks {
        assert!(slots == 4 && argv[3].is_none(), "pubsub owns the fourth process arguments");
        extras[3] = format!("&[&{:?}, &{:?}]", publish.as_bytes(), subscribe.as_bytes());
    }
    if socket_service == Some("3") {
        let client_mask = format!("&[&{:?}]", if slots == 6 { &b"55"[..] } else if five_active { &b"23"[..] } else { &b"7"[..] });
        assert!(argv[3].is_none() || extras[3] == client_mask, "socket broker 3 requires its profile client mask");
        extras[3] = client_mask;
    }
    let env_slots = environ[..slots].iter().enumerate()
        .map(|(slot, v)| native_env_literals(slot, v.as_deref().unwrap_or(""), argv[slot].as_deref()))
        .collect::<Vec<_>>().join(", ");
    let extra_slots = extras.join(", ");
    let thread_bases = thread_priorities.unwrap_or_default();
    let mut generated = format!(
        "pub const NATIVE_BATCH_JOBS: [(u64, u64); {slots}] = {batch_jobs:?};\npub const NATIVE_THREAD_PRIORITIES: [u8; 4] = {thread_bases:?};\npub const NATIVE_LOTTERY_SEED: u64 = {seed};\npub const NATIVE_LOTTERY_HORIZON: usize = {horizon};\npub const NATIVE_LOTTERY_WINDOW: usize = {width};\npub const NATIVE_LOTTERY_FLOORS: [u8; {slots}] = {counts:?};\npub const NATIVE_WEIGHTED_NOTIFY_MODE: &str = {notify_mode:?};\npub const NATIVE_WEIGHTED_NOTIFY_COUNT: u64 = {notify_count};\npub const NATIVE_SERVER_SLOT_MS: u64 = {slot_ms};\npub const NATIVE_SERVER_QUOTA: u64 = {quota};\npub const NATIVE_SERVER_PERIOD: u64 = {period};\npub const NATIVE_SERVER_CREDITS: usize = {credits};\npub const NATIVE_PARTITION_WINDOWS: &[(Option<usize>, u64)] = &{windows:?};\npub const NATIVE_ARGV_EXTRAS: [&[&[u8]]; {slots}] = [{extra_slots}];\npub const NATIVE_ENV: [&[&[u8]]; {slots}] = [{env_slots}];\npub const NATIVE_POLICY: &str = {mode:?};\npub const NATIVE_PRIORITIES: [u8; {slots}] = {values:?};\npub const NATIVE_WEIGHTS: [u32; {slots}] = {slot_weights:?};\npub const NATIVE_DEADLINE_LLF: bool = {llf};\npub const NATIVE_DEADLINE_SERVICE_MASK: u16 = {service_mask};\npub const NATIVE_DEADLINE_SWITCH_CAP: u64 = {switch_cap};\npub const NATIVE_EDF_JOBS: [(u64, u64, u64); {job_count}] = {jobs:?};\npub const NATIVE_PERIODIC: [(u64, u64, u64); {slots}] = {periods:?};\npub const NATIVE_RESERVATIONS: [(u32, u32); {slots}] = {servers:?};\npub const NATIVE_CLASSES: [u8; {slots}] = {classes:?};\npub const NATIVE_ALLOTMENT_TICKS: [u64; 3] = {allotments:?};\npub const NATIVE_BOOST_TICKS: u64 = {boost};\npub const NATIVE_QUANTUM_TICKS: u64 = {ticks};\n"
    );
    let path = std::path::PathBuf::from(env::var_os("OUT_DIR").unwrap()).join("native_schedule.rs");
    if mode == "extension" {
        generated.push_str("include!(concat!(env!(\"OUT_DIR\"), \"/native_extension_ops.rs\"));\n");
    }
    if let Some(constants) = pipe_config {
        generated.push_str(constants);
        println!("cargo::rustc-cfg=jnox_native_pipe_ipc");
    }
    if let Some(raw) = loan_route {
        assert!((2..=3).contains(&slots), "loans require two or three process slots");
        let pair = parse_ipc_route(raw, slots);
        generated.push_str(&format!("pub const NATIVE_LOAN_ROUTE: [usize; 2] = {pair:?};\n"));
        println!("cargo::rustc-cfg=jnox_native_loan_ipc");
    }
    let capability_backend = caps.iter().any(Option::is_some);
    if capability_backend {
        assert!((2..=3).contains(&slots), "capabilities require two or three process slots");
        let mut grants = Vec::new();
        let mut counts = vec![0; slots];
        for item in caps[0].into_iter().flat_map(|raw| raw.split(',')) {
            let [o @ b'0'..=b'2', b':', t @ b'0'..=b'2', b':', r @ b'1'..=b'3'] = *item.as_bytes() else {
                panic!("expected capability grant OWNER:TARGET:RIGHTS, slots 0..2 and rights 1..3");
            };
            let (owner, target, rights) = (usize::from(o-b'0'), usize::from(t-b'0'), r-b'0');
            assert!(owner < slots && target < slots, "capability grant references absent slot");
            assert!(counts[owner] < 4 && !grants.contains(&(owner,target,rights)), "duplicate or excess capability grant");
            counts[owner] += 1;
            grants.push((owner,target,rights));
        }
        let mut routes = vec![0u8; slots];
        for item in caps[1].into_iter().flat_map(|raw| raw.split(',')) {
            let [src, dst] = parse_ipc_route(item, slots);
            let bit = 1u8 << dst;
            assert!(routes[src] & bit == 0, "duplicate capability route");
            routes[src] |= bit;
        }
        generated.push_str(&format!("pub const NATIVE_CAP_GRANTS: &[(usize, usize, u8)] = &{grants:?};\npub const NATIVE_CAP_ROUTES: [u8; {slots}] = {routes:?};\n"));
        println!("cargo::rustc-cfg=jnox_native_capability_ipc");
    }
    for (raw, name, cfg) in [
        (ipc_grants[0], "NATIVE_IPC_ROUTES", "jnox_native_sync_ipc"),
        (ipc_grants[1], "NATIVE_MAILBOX_ROUTES", "jnox_native_mailbox_ipc"),
        (ipc_grants[2], "NATIVE_NOTIFY_ROUTES", "jnox_native_notify_ipc"),
    ] {
        if raw.is_none() && !(capability_backend && cfg == "jnox_native_mailbox_ipc") {
            continue;
        }
        let maximum = if cfg == "jnox_native_sync_ipc" && slots == 6 { 6 } else if cfg == "jnox_native_sync_ipc" { 5 } else { 3 };
        assert!((2..=maximum).contains(&slots), "unsupported process count for IPC configuration");
        let mut routes = vec![0u8; slots];
        for pair in raw.into_iter().flat_map(|list| list.split(',')) {
            let [caller, server] = parse_ipc_route(pair, slots);
            let bit = 1u8 << server;
            assert_eq!(routes[caller] & bit, 0, "duplicate IPC route");
            routes[caller] |= bit;
        }
        if cfg == "jnox_native_sync_ipc" {
            if topic_masks.is_some() {
                assert!(routes[..3].iter().all(|mask| mask & 8 != 0), "pubsub requires IPC routes 0:3, 1:3 and 2:3");
                generated.push_str("pub const NATIVE_PUBSUB_SERVICE: usize = 3;\n");
                println!("cargo::rustc-cfg=jnox_native_pubsub_service");
            }
            if let Some(raw_slot) = socket_service {
                let slot = match raw_slot {
                    "0" => 0usize,
                    "1" => 1,
                    "2" => 2,
                    "3" => 3,
                    _ => panic!("invalid socket service slot"),
                };
                if slot == 3 {
                    assert!(routes[..3] == [8, 8, 8] && routes[3] == 0 && routes.get(4).copied().unwrap_or(0) == (if five_active || slots == 6 { 8 } else { 0 })
                        && (slots != 6 || routes[5] == 8), "display/socket routes must match the selected profile");
                } else {
                    assert!(slots < 4 || topic_masks.is_some(), "four native socket processes require display broker 3 or a separate pubsub service");
                }
                assert!(slots < 4 || routes[3] & (1 << slot) == 0, "socket service accepts identities 0..2");
                assert!(slot < slots && routes.iter().any(|mask| *mask & (1u8 << slot) != 0),
                    "socket service requires a live slot with inbound synchronous IPC rights");
                generated.push_str(&format!("pub const NATIVE_SOCKET_SERVICE: usize = {slot};\n"));
                println!("cargo::rustc-cfg=jnox_native_socket_service");
            }
        }
        generated.push_str(&format!("pub const {name}: [u8; {slots}] = {routes:?};\n"));
        println!("cargo::rustc-cfg={cfg}");
    }
    if let Some(constants) = amc_constants {
        generated.push_str(&constants);
        println!("cargo::rustc-cfg=jnox_native_amc");
    }
    if let Some(raw) = hierarchy {
        generated.push_str(&build_native_hierarchy::constants(raw, slots));
        println!("cargo::rustc-cfg=jnox_native_hierarchy");
    }
    std::fs::write(path, generated).expect("write native schedule");
}

fn package_native_image(source: &str, expected: &str, name: &str, digest_env: &str) {
    use std::{fs, path::Path, process::Command};
    assert!(expected.len() == 64 && expected.bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f')),
        "native ELF needs a lowercase SHA-256");
    let source = Path::new(source).canonicalize().expect("locate native ELF");
    println!("cargo::rerun-if-changed={}", source.display());
    let output = Path::new(&env::var_os("OUT_DIR").expect("missing Cargo output directory"))
        .join(name);
    let len = fs::copy(source, &output).expect("snapshot native ELF");
    assert!((64..=8 * 1024 * 1024).contains(&len), "native ELF package size");
    let actual = Command::new("sha256sum").arg(&output).output().expect("run sha256sum");
    let digest = std::str::from_utf8(&actual.stdout).expect("read ELF digest").split_whitespace().next();
    assert!(actual.status.success() && digest == Some(expected), "native ELF hash mismatch");
    println!("cargo::rustc-env={digest_env}={expected}");
}
