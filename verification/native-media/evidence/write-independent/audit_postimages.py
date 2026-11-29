"""Independently verify the full media delta, namespace and each host file after the twelve-boot run."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from FATtools import Volume

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("gate", type=Path)
args = parser.parse_args()
if not __debug__:
    parser.error("run with Python assertions enabled")
rundir = args.gate.resolve()


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def checked(*args):
    return subprocess.check_output(args, stderr=subprocess.DEVNULL, text=True)


def listing(fmt, path):
    if fmt == "fat32":
        return sorted(n[2:].strip("/") for n in checked("mdir", "-i", path, "-b", "-s", "::/").splitlines())
    if fmt == "exfat":
        v = Volume.vopen(str(path), "rb", what="volume")
        try:
            return sorted([*v.listdir(), *("DOCS/" + n for n in v.opendir("DOCS").listdir())])
        finally:
            Volume.vclose(v)
    out = []
    for folder in ("/", "/DOCS", "/lost+found"):
        for line in checked("debugfs", "-R", "ls -p " + folder, path).splitlines():
            if not line.startswith("/"):
                continue
            n = line.split("/")[5]
            if n not in ("", ".", ".."):
                out.append((folder.rstrip("/") + "/" + n).lstrip("/"))
    return sorted(out)


original = (rundir / "input/DOCS/HELLO.BIN").read_bytes()
root = (rundir / "input/ROOT.BIN").read_bytes()
patch = (rundir / "patch.bin").read_bytes()
assert len(patch) == 43
updated = original[:509] + patch + original[552:]
gate = json.loads((rundir / "result.json").read_text())
assert set(gate["formats"]) == {"fat32", "exfat", "ext4"}
for fmt, f in gate["formats"].items():
    d = rundir / fmt
    baseline = d / (fmt + ".raw")
    actual = d / "write.raw"
    ns = listing(fmt, baseline)
    expected_ns = sorted(
        ["DOCS", "DOCS/HELLO.BIN", "EMPTY.BIN", "ROOT.BIN"] + (["lost+found"] if fmt == "ext4" else [])
    )
    assert ns == listing(fmt, actual) == expected_ns
    before, after = baseline.read_bytes(), actual.read_bytes()
    indices = []
    for start in range(0, len(before), 4096):
        a, b = before[start : start + 4096], after[start : start + 4096]
        if a != b:
            indices.extend(start + i for i, (x, y) in enumerate(zip(a, b)) if x != y)
    assert len(before) == len(after) == 64 * 1024 * 1024
    anchors = []
    for start in (0, 512):
        tag = original[start + 128 : start + 192]
        assert before.count(tag) == 1
        anchors.append(before.index(tag) - 128)
    assert all(x % 512 == 0 for x in anchors)
    allowed = {anchors[0] + i: patch[i - 509] for i in range(509, 512)}
    allowed.update({anchors[1] + i: patch[i + 3] for i in range(40)})
    assert set(indices) == {i for i, v in allowed.items() if before[i] != v}
    assert all(after[i] == v for i, v in allowed.items())
    for output, data in [("host-readback.bin", updated), ("host-empty.bin", b""), ("host-root.bin", root)]:
        assert (d / "standard-read" / output).read_bytes() == data
    cold = f["write"]["cold"]
    assert cold["readback_sha256"] == sha(updated) and cold["root_readback_sha256"] == sha(root)
    print(fmt, "changed bytes", len(indices), "sector LBAs", [n // 512 for n in anchors], "paths", ns)
