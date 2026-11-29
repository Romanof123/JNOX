"""Observe an authenticated resident Xwayland replacement in a fresh guest."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import time

from boot import GEOMETRY, REPO, ROLES, Tablet, executable_ranges, expected_scene, observe, request, wait_frame
from runtime_image import verify_profile

SIX = (*ROLES, "standby-xwayland")
ENTRY = re.compile(rb"(?m)^NATIVE EL0 ENTRY_TTBR PID ([0-5]) ([0-9]{1,20})\r?\n")
ENTERED = re.compile(rb"(?m)^NATIVE EL0 ENTERED PID ([0-5])\r?\n")
EXIT5 = re.compile(rb"(?m)^NATIVE EL0 (RETIRED|EXIT) PID 5 (-?[0-9]{1,10})\r?\n")
IMAGE = re.compile(rb"(?m)^NATIVE EL0 (ELF|PEER ELF|PEER[2-5] ELF) ([a-f0-9]{64})\r?\n")
CLIENT = ("GEN1_SETUP", "GEN1_WINDOW", "GEN1_INPUT", "RETIRED",
          "GEN2_SETUP", "GEN2_WINDOW", "GEN2_INPUT")
PEER_EOF_CLIENT = (*CLIENT[:3], "GEN1_EOF", *CLIENT[3:])
CLIENT_LINE = re.compile(rb"(?m)^JNOX MOSAIC (" + b"|".join(x.encode() for x in PEER_EOF_CLIENT) + rb")\r?\n")


def scene(generation, changed):
    pixels = expected_scene(changed)
    if generation == 2:
        for y in range(16, 144):
            start = (y * GEOMETRY[2] + 16) * 3
            pixels[start:start + 64 * 3] = bytes.fromhex("995bd6") * 64
    return pixels


def verify_package(work, peer_eof=False, primary_loss=False):
    identity = json.loads((work / "workload.json").read_text())
    package = work / "package"
    manifest = json.loads((package / "manifest.json").read_text())
    kernel = package / "kernel.elf"
    if (tuple(identity["role_order"]) != SIX or len(manifest["slots"]) != 6 or
            hashlib.sha256(kernel.read_bytes()).hexdigest() != identity["kernel_sha256"]):
        raise ValueError("unexpected replacement package")
    policy = manifest["xwayland_standby"]
    for name, value in dict(primary=1, standby=5, broker=3, arming_client=4,
                            compositor=0, tiles=2, max_admissions=1).items():
        if policy[name] != value:
            raise ValueError("unexpected replacement profile")
    slots = manifest["slots"]
    if slots[5].get("dormant_at_boot") is not True:
        raise ValueError("missing dormant standby")
    ranges = {"kernel": executable_ranges(kernel)}
    for pid, (role, slot) in enumerate(zip(SIX, slots)):
        image = package / slot["elf"]
        digest = hashlib.sha256(image.read_bytes()).hexdigest()
        if digest != slot["elf_sha256"] or digest != identity["elf_sha256"][role] or slot["slot"] != pid:
            raise ValueError("packaged role changed")
        ranges[role] = executable_ranges(image)
    eof = peer_eof or primary_loss
    mode = "unix-peer-eof" if eof else "unix-reconnect"
    if (slots[4]["argv"][1:] != [mode] or identity.get("xwayland_peer_eof", False) is not eof
            or identity.get("xwayland_primary_loss", False) is not primary_loss):
        raise ValueError("Mosaic reconnect profile required")
    if any(slots[1][key] != slots[5][key] for key in ("elf_sha256", "argv", "environment")):
        raise ValueError("different server images or startup vectors")
    server_image = identity["server_image"]
    if (server_image["runtime_sha256"] != slots[1]["elf_sha256"]
            or server_image != json.loads((work / "server-image.json").read_text())):
        raise ValueError("packaged Xwayland differs from the derived link image")
    verify_profile(server_image, package / slots[1]["elf"], primary_loss)
    for key in ("public_pid", "asid", "expected_ttbr0_el1"):
        if len({s[key] for s in slots}) != 6:
            raise ValueError("overlapping process identities")
    return identity, kernel, manifest, ranges


class Rotation:
    def __init__(self, work, manifest, output, peer_eof=False, primary_loss=False):
        self.slots = manifest["slots"]
        self.work = work
        self.manifest = manifest
        self.output = output
        self.times = {}
        self.start = None
        self.permit_retirement = False
        self.permit_shutdown = False
        self.client = []
        self.peer_eof = peer_eof or primary_loss
        self.primary_loss = primary_loss
        self.primary_status = 86 if primary_loss else 0
        if primary_loss:
            banners = (b"ELF", b"PEER ELF", b"PEER2 ELF", b"PEER3 ELF", b"PEER4 ELF", b"PEER5 ELF")
            self.images = [(banner, slot["elf_sha256"].encode()) for banner, slot in zip(banners, self.slots)]

    def update(self, events, receipt, exits):
        now = time.monotonic()
        if self.start is None:
            self.start = now
        entries = {}
        for match in ENTRY.finditer(events):
            pid, root = map(int, match.groups())
            if pid in entries or root != self.slots[pid]["expected_ttbr0_el1"]:
                raise ValueError("unexpected live address space")
            entries[pid] = match.start()
        entered = {}
        for match in ENTERED.finditer(events):
            pid = int(match[1])
            if pid in entered:
                raise ValueError("repeated first syscall")
            entered[pid] = match.start()
        client = list(CLIENT_LINE.finditer(events))
        self.client = [m[1].decode() for m in client]
        expected = PEER_EOF_CLIENT if self.peer_eof else CLIENT
        if self.client != list(expected[:len(client)]):
            raise ValueError("inconsistent Mosaic callback order")
        positions = {m[1].decode(): m.start() for m in client}
        if self.primary_loss and "GEN1_SETUP" in positions:
            if IMAGE.findall(events) != self.images:
                raise ValueError("guest did not announce the six expected packaged images in slot order")
            receipt["boot_image_roles"] = list(SIX)
        if "GEN1_EOF" in positions and not self.permit_retirement:
            raise ValueError("premature transport EOF")
        for label, line in (("retirement", f"NATIVE EL0 RETIRED PID 1 {self.primary_status}".encode()),
                            ("admission", b"NATIVE EL0 X11_ADMITTED PID 5")):
            markers = list(re.finditer(rb"(?m)^" + line + rb"\r?\n", events))
            if len(markers) > 1 or markers and not self.permit_retirement:
                raise ValueError("unplanned or duplicate transfer")
            if markers:
                positions[label] = markers[0].start()
        if 5 in entries:
            positions["standby_entry"] = entries[5]
        if 5 in entered:
            positions["standby_syscall"] = entered[5]
        for chain in (("GEN1_INPUT", "retirement", "admission", "standby_entry", "standby_syscall", "GEN2_SETUP"),
                      ("admission", "RETIRED", "GEN2_SETUP")):
            for before, after in zip(chain, chain[1:]):
                if after in positions and positions.get(before, len(events)) >= positions[after]:
                    raise ValueError("out of order transfer")
        for marker in positions:
            self.times.setdefault(marker, now - self.start)
        if "GEN1_SETUP" in positions and any(entries.get(i, len(events)) >= positions["GEN1_SETUP"]
                                             or entered.get(i, len(events)) >= positions["GEN1_SETUP"]
                                             for i in (1, 4)):
            raise ValueError("missing live primary or Mosaic identity")
        seen5 = set()
        for kind, raw in EXIT5.findall(events):
            if kind in seen5 or int(raw) != 0:
                raise ValueError("unexpected standby exit")
            seen5.add(kind)
            exits[5] = 0
            if kind == b"EXIT":
                receipt["terminal_exits"][5] = 0
        if b"NATIVE EL0 DISMISSED PID 5" in events:
            raise ValueError("standby dismissed")
        if not self.permit_shutdown and any(pid != 1 for pid in exits):
            raise ValueError("resident exited before final input")
        receipt["observed_seconds"] = dict(self.times)
        receipt["mosaic_callbacks"] = list(self.client)
        receipt["first_syscalls"] = sorted(entered)
        receipt["address_spaces"] = {
            SIX[i]: {k: self.slots[i][k] for k in ("public_pid", "asid", "expected_ttbr0_el1")}
            for i in sorted(entries)
        }

    def run(self, qmp, proc, frame, kernel, private, receipt, tick):
        if not any(m["current"] and m["absolute"] for m in request(qmp, "query-mice")):
            raise ValueError("virtio tablet unavailable")
        receipt["stage"] = "waiting for tablet"
        tablet = Tablet(qmp, kernel, private, receipt, tick)
        tablet.motion(2, 2)

        def callback(marker):
            receipt["stage"] = "waiting for " + marker
            while True:
                tick()
                if marker in self.client:
                    return
                time.sleep(.05)

        receipt["stage"] = "initializing Tiles continuity probe"
        try:
            from rotation_tiles import TilesProbe, role_witness_address
        except ImportError as error:
            raise ValueError("Tiles continuity probe unavailable") from error
        tiles = TilesProbe(self.work, self.manifest)
        if self.primary_loss:
            from rotation_lock import LockProbe
            locks = LockProbe(kernel, self.work / "package", self.slots, qmp, private)
        if self.peer_eof:
            compositor = self.work / "package" / self.slots[0]["elf"]
            address = role_witness_address(kernel, compositor, 0, "jnox_wayland_focused_close", 16)
            path = private / "focused-close"

            def close_receipt():
                request(qmp, "pmemsave", val=address, size=16, filename=str(path))
                return struct.unpack("<2Q", path.read_bytes())

        for generation in (1, 2):
            callback(f"GEN{generation}_WINDOW")
            if self.primary_loss and generation == 2:
                receipt["stage"] = "checking successor recovery of the primary lock"
                locks.recovered(receipt)
            captures = self.output / f"generation-{generation}"
            captures.mkdir()
            for changed in (False, True):
                color = "blue" if changed else "coral"
                receipt["stage"] = f"checking generation {generation} {color} frame"
                wait_frame(qmp, proc, frame, scene(generation, changed), color,
                           not changed, tick, receipt, captures)
                observed = receipt["frames"][-1]
                observed.update(capture=(captures.relative_to(self.output) / observed["capture"]).as_posix(),
                                generation=generation, observed_seconds=time.monotonic() - self.start)
                if not changed:
                    receipt["stage"] = f"checking Tiles input in generation {generation}"
                    tiles.exercise(generation, qmp, proc, tablet, private, receipt, tick)
                    receipt["stage"] = f"restoring generation {generation} Mosaic focus"
                    wait_frame(qmp, proc, frame, scene(generation, False), color, True, tick,
                               {"frames": []}, None)
                if self.peer_eof and generation == 1 and changed:
                    # Mosaic still owns its live X11 connection. Only the front
                    # Xwayland toplevel receives the normal Wayland close request.
                    if close_receipt() != (0, 0):
                        raise ValueError("compositor already queued a focused close")
                    if self.primary_loss:
                        locks.before_close()
                    self.permit_retirement = True
                    proc.stdin.write(b"c")
                    proc.stdin.flush()
                    callback("GEN1_EOF")
                    peer, top = close_receipt()
                    if peer not in (1, 2) or not 0 < top <= 0xffffffff:
                        raise ValueError("compositor did not queue the focused toplevel close")
                    receipt["focused_close"] = {"connection_slot": peer - 1, "toplevel_object": top}
                    receipt["stage"] = "waiting for primary retirement after focused close"
                    while 1 not in tick():
                        time.sleep(.05)
                    if self.primary_loss:
                        receipt["stage"] = "checking the retired primary's lock"
                        locks.retired(receipt)
                    continue
                tablet.motion(70, 75)
                if changed:
                    if generation == 1:
                        self.permit_retirement = True
                    else:
                        self.permit_shutdown = True
                elif f"GEN{generation}_INPUT" in self.client:
                    raise ValueError("Mosaic reported input before tablet press")
                tablet.button(True)
                if not changed:
                    callback(f"GEN{generation}_INPUT")
                else:
                    while (1 if generation == 1 else 4) not in tick():
                        time.sleep(.05)
                tablet.button(False)
                tablet.motion(2, 2)
        receipt["stage"] = "waiting for standby last-client termination"
        while 5 not in tick():
            time.sleep(.1)
        if any(i in receipt["exits"] for i in (0, 2, 3)):
            raise ValueError("native services exited before session close")
        proc.stdin.write(b"q")
        proc.stdin.flush()
        receipt["stage"] = "closing six-role session"
        while True:
            tick()
            if len(receipt["terminal_exits"]) == 6:
                break
            time.sleep(.1)
        if len(receipt["address_spaces"]) != 6 or len(receipt["first_syscalls"]) != 6:
            raise ValueError("missing live role identities")
        receipt["retirement_to_successor_frame_seconds"] = (
            receipt["frames"][2]["observed_seconds"] - self.times["retirement"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("out", type=Path, help="fresh directory for the derived JSON")
    parser.add_argument("lock", type=Path)
    parser.add_argument("--timeout", type=int, default=120)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--peer-eof", action="store_true",
                      help="require server-first X11 EOF in the focused-close package")
    mode.add_argument("--primary-loss", action="store_true",
                      help="require the identified self-exit fixture and stale-lock recovery")
    parser.add_argument("--package-from", type=Path,
                        help="build a fresh primary-loss package from the fixture link under the observation lock")
    parser.add_argument("--boot-utc-seconds", type=int, help="UTC seed when building a fresh fixture package")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("timeout must be positive")
    if (args.package_from is None) != (args.boot_utc_seconds is None) or (args.package_from and not args.primary_loss):
        parser.error("--package-from and --boot-utc-seconds require each other and --primary-loss")
    os.umask(0o077)
    work = args.workspace.resolve()
    with args.lock.open("a") as lock, tempfile.TemporaryDirectory() as temp:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.package_from:
            from package import package
            package(args.package_from.resolve(), work, args.boot_utc_seconds, primary_loss=True)
        identity, kernel, manifest, ranges = verify_package(work, args.peer_eof, args.primary_loss)
        rotation = Rotation(work, manifest, args.out, args.peer_eof, args.primary_loss)
        receipt = {"kernel_sha256": identity["kernel_sha256"],
                   "server_elf_sha256": identity["elf_sha256"]["xwayland"]}
        if args.primary_loss:
            receipt["departure"] = "diagnostic-primary-self-exit"
            fixture = identity["server_image"]["primary_loss"]
            receipt["primary_loss_build"] = {key: fixture[key] for key in
                                             ("kind", "canonical_elf_sha256", "server_elf_sha256", "patch_sha256",
                                              "witness_source_sha256", "release_sha256")}
        elif args.peer_eof:
            receipt["departure"] = "focused-server-close"
        args.out.mkdir()
        private = Path(temp)
        subprocess.run([sys.executable, REPO / "examples/native-x11/local_profile.py", "prepare",
                        private / "authority", "--node", "guest-x11"], check=True)
        try:
            observe(kernel, private / "rotation", "rotation", args.timeout, receipt, identity,
                    ranges, None, rotation)
        except (OSError, ValueError, RuntimeError, TimeoutError) as error:
            receipt["error_type"] = type(error).__name__
        (args.out / "rotation.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return 0 if receipt.get("completed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
