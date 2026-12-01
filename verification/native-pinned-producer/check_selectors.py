"""Exercise the #520 CLI and a previously built, native-host Cargo selector. No guest build."""
import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("repo", type=Path)
    p.add_argument("apps", type=Path, help="directory with existing producer, reader and checksum ELF files")
    p.add_argument("selector", type=Path, help="existing native host build-script-build from the candidate")
    p.add_argument("output", type=Path)
    args = p.parse_args()
    repo, apps, selector = (s.resolve(strict=True) for s in (args.repo, args.apps, args.selector))
    output = args.output.resolve()
    sys.path.insert(0, str(repo / "tools"))
    import build_native_el0 as pack
    os.chdir(repo)
    os.environ["PATH"] = str(Path.home()/".cargo/bin") + os.pathsep + os.environ["PATH"]
    input_files = ["tools/build_native_el0.py", "kernel/build.rs", "examples/native-loan/producer.c",
                   "examples/native-loan/reader/src/main.rs"]
    report = {"host_only": True, "base": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
              "sources_sha256": {k:sha(repo/k) for k in input_files},
              "host_selector_sha256": sha(selector), "cli": {}, "selector": {},
              "replay": "python3 check_selectors.py REPO APP_ELF_DIR EXISTING_HOST_BUILD_SCRIPT OUTPUT.json"}
    elf = [str(apps / (name+".elf")) for name in ("producer", "reader", "checksum")]
    report["role_elf_sha256"] = {Path(path).name:sha(Path(path)) for path in elf}
    real_run = subprocess.run
    class KernelCommand(Exception):
        pass
    def intercept(command, *a, **kw):
        if "tools/build_kernel.py" in command:
            raise KernelCommand(kw["env"])
        return real_run(command, *a, **kw)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        def cli(name, extra, expected=None, board="virt", policy="fifo", route=("0:1",), slots=3):
            cmd = ["tools/build_native_el0.py", "--out", str(work/name), "--board", board, "--policy", policy,
                   "--elf", elf[0]]
            if policy in ("fifo","rr"):
                cmd += ["--priority","7"]
            for n in range(1,slots):
                cmd += ["--peer-elf", elf[n]]
                if policy in ("fifo","rr"):
                    cmd += ["--peer-priority", str(8 - n * 2)]
            if policy == "rr":
                cmd += ["--quantum-ticks","625000"]
            for pair in route:
                cmd += ["--loan-route",pair]
            cmd += extra
            err = io.StringIO()
            with patch.object(sys, "argv", cmd), patch.object(subprocess, "run", intercept), contextlib.redirect_stderr(err):
                try:
                    pack.main()
                except KernelCommand as stop:
                    assert expected is None, (name, "accepted")
                    env = stop.args[0]
                    report["cli"][name] = {k:env[k] for k in ("JNOX_NATIVE_SECONDARY_STARTUP","JNOX_NATIVE_CROSS_CORE") if k in env}
                    return env
                except SystemExit as rejected:
                    line = err.getvalue().splitlines()[-1].split("error: ")[-1]
                    assert expected and rejected.code == 2 and expected in line, (name,line)
                    assert not (work/name).exists(), name
                    report["cli"][name] = line
                    return
            raise AssertionError(name)

        cross = ["--cross-core-loan"]
        shape = "requires three ordinary FIFO/RR slots on virt"
        grants = "supports the loan route only"
        cases = [
            ("contradictory", cross+["--secondary-startup"], "not allowed with argument", {}),
            ("missing_route", cross, shape, {"route":[]}),
            ("reversed_route", cross, shape, {"route":["1:0"]}),
            ("absent_peer", cross, shape, {"slots":2}),
            ("pi4", cross, shape, {"board":"pi4"}),
            ("zcu102", cross, "zcu102 requires --task-policy", {"board":"zcu102"}),
            ("edf", cross+["--job","0,3,1","--peer-job","0,4,1","--peer-job","0,5,1"], shape, {"policy":"edf"}),
            ("ipc", cross+["--ipc-route","2:0"], grants, {}),
            ("mailbox", cross+["--mailbox-route","1:0"], grants, {}),
            ("notify", cross+["--notify-route","0:1"], grants, {}),
            ("cap_grant", cross+["--cap-grant","0:1:1"], grants, {}),
            ("cap_route", cross+["--cap-route","2:0"], grants, {}),
            ("pipes", cross+["--pipes"], grants, {}),
            ("waitset", cross+["--waitset","--notify-route","0:1"], grants, {}),
            ("socket_net", cross+["--socket-service","0","--net-service","0","--ipc-route","1:0"], grants, {}),
            ("threads", cross+["--threads","2"], "thread scheduling requires", {}),
            ("extra_route", cross+["--loan-route","1:2"], "may appear only once", {}),
        ]
        for name, opts, msg, opts2 in cases:
            cli(name,opts,msg,**opts2)
        modes = {}
        for policy in ("fifo", "rr"):
            for label, flags in [("default",[]),("parked",["--secondary-startup"]),("cross",cross)]:
                modes[label+"_"+policy] = cli(label+"_"+policy,flags,policy=policy)

        def cfg(name, env, expected_cfg=None, error=None, edits=None):
            changes = dict(env)
            for key, val in (edits or {}).items():
                if val is None:
                    changes.pop(key,None)
                else:
                    changes[key] = val
            stage = work / ("raw-" + name)
            stage.mkdir()
            changes.update(OUT_DIR=str(stage), TARGET="aarch64-unknown-none")
            result = real_run([selector], cwd=repo/"kernel", env=changes, capture_output=True, text=True)
            if error:
                assert result.returncode and error in result.stderr, (name,result.stderr)
                assert not (stage/"native_user.elf").exists(), name
                report["selector"][name] = error
            else:
                assert result.returncode == 0, (name,result.stderr)
                cfgs = [c.removeprefix("cargo::rustc-cfg=") for c in result.stdout.splitlines()
                        if c in ("cargo::rustc-cfg=jnox_native_secondary_startup","cargo::rustc-cfg=jnox_native_cross_core")]
                assert set(cfgs) == set(expected_cfg), (name,cfgs)
                report["selector"][name] = cfgs
        park = "jnox_native_secondary_startup"
        for name, env in modes.items():
            cfg(name, env, [] if name.startswith("default") else [park] if name.startswith("parked") else [park, "jnox_native_cross_core"])
        for name, edits, msg in [
            ("contradictory", {"JNOX_NATIVE_SECONDARY_STARTUP":"1"}, "excludes the parked-secondary option"),
            ("invalid_value",{"JNOX_NATIVE_CROSS_CORE":"2"},"JNOX_NATIVE_CROSS_CORE=1"),
            ("missing_route",{"JNOX_NATIVE_LOAN_ROUTE":None},"secondary startup requires three ordinary"),
            ("reversed_route",{"JNOX_NATIVE_LOAN_ROUTE":"1:0"},"secondary startup requires three ordinary"),
            ("missing_peer",{"JNOX_NATIVE_PEER2_ELF":None,"JNOX_NATIVE_PEER2_ELF_SHA256":None},"secondary startup requires three ordinary"),
            ("pi4",{"JNOX_BOARD":"pi4"},"IPC routes require ordinary FIFO/RR processes on virt"),
            ("edf",{"JNOX_NATIVE_POLICY":"edf"},"IPC routes require ordinary FIFO/RR processes on virt"),
            ("ipc",{"JNOX_NATIVE_IPC_ROUTES":"2:0"},grants),
            ("notify",{"JNOX_NATIVE_NOTIFY_ROUTES":"1:0"},grants),
            ("cap_route",{"JNOX_NATIVE_CAP_ROUTES":"2:0"},grants),
            ("pipes",{"JNOX_NATIVE_PIPES":"1"},grants),
        ]:
            cfg(name,modes["cross_fifo"],error=msg,edits=edits)
    report["cli_boundary"] = "The host packager was stopped at its kernel command. No compiler or QEMU ran."
    report["selector_boundary"] = "The previously built host selector directly staged existing ELF inputs in temporary directories."
    output.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(len(report["cli"]), "CLI and",len(report["selector"]),"raw host selector cases passed")

if __name__ == "__main__":
    main()
