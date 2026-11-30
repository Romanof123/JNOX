"""Check that incomplete bench image sets park at EL3 before either lower-world entry."""

import argparse
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import tempfile
import time

from gdb_remote import Remote, require
from observe import symbols
from pack_flash import TEE_ENTRY, pack


def check_case(images, case, flash, work):
    watch = symbols(images / "monitor.elf", "monitor_bad_handoff monitor_fault monitor_enter_normal")
    watch.update(tee=TEE_ENTRY, kernel=0x40200000)
    with tempfile.TemporaryDirectory() as tmp:
        bios = Path(tmp, "flash.bin")
        bios.write_bytes(flash)
        rsp = Path(tmp, "rsp")
        cmd = ["qemu-system-aarch64", "-machine", "virt-6.2,secure=on,virtualization=off,gic-version=2",
               "-cpu", "cortex-a72", "-smp", "1", "-m", "128M", "-accel", "tcg", "-nodefaults",
               "-display", "none", "-serial", "none", "-monitor", "none", "-S",
               "-gdb", f"unix:{rsp},server=on,wait=off", "-bios", str(bios)]
        if case != "absent-kernel":
            cmd.extend(["-device", f"loader,file={images / 'ordinary.elf'}"])
        with (work / (case + ".stderr")).open("wb") as err:
            proc = subprocess.Popen(cmd, stderr=err)
            try:
                deadline = time.monotonic() + 10
                while not rsp.exists():
                    require(proc.poll() is None and time.monotonic() < deadline, "QEMU startup")
                    time.sleep(.02)
                with socket.socket(socket.AF_UNIX) as sock:
                    sock.settimeout(10)
                    sock.connect(str(rsp))
                    remote = Remote(sock)
                    require(remote.get("PC") == 0 and (remote.get("CPSR") >> 2) & 3 == 3, "EL3 reset")
                    for pc in watch.values():
                        remote.breakpoint(pc, True)
                    rejection = remote.run("c")
                    require(rejection == watch["monitor_bad_handoff"], f"first stop {rejection:#x}")
                    remote.breakpoint(rejection, False)
                    stop = remote.run("s")
                    require(stop == watch["monitor_fault"] and (remote.get("CPSR") >> 2) & 3 == 3,
                            "missing EL3 fault landing")
                    return {"case": case, "flash_sha256": hashlib.sha256(flash).hexdigest(),
                            "rejection_pc": hex(rejection), "fault_pc": hex(stop), "current_el": 3}
            finally:
                proc.terminate()
                proc.wait(timeout=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    flash = pack(args.images / "monitor.elf", args.images / "tee.elf")
    require(flash == (args.images / "combined.bin").read_bytes(), "input ROM mismatch")
    rows = []
    for name, image in [("absent-tee", flash[:TEE_ENTRY]), ("absent-kernel", flash)]:
        rows.append(check_case(args.images, name, image, args.out))
    (args.out / "result.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    print("PASS", *(row["case"] for row in rows))
