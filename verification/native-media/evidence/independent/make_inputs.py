"""Generate issue 485 acceptance inputs without filesystem implementation code."""
import hashlib
import json
import sys
from pathlib import Path


def make(output):
    output.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for index, fs in enumerate(("fat32", "exfat", "ext4")):
        directory = output / fs
        directory.mkdir(exist_ok=True)
        for name, length in (("nested", 4096 + (index + 1) * 17),
                             ("root", 19 + index), ("empty", 0)):
            tag = f"jnox-485:independent:20261129:v1:{fs}:{name}".encode("ascii")
            data = hashlib.shake_256(tag).digest(length)
            (directory / name).write_bytes(data)
            manifest[f"{fs}/{name}"] = {
                "length": length, "sha256": hashlib.sha256(data).hexdigest()
            }
    print(json.dumps(manifest, indent=2, sort_keys=True))


if __name__ == "__main__":
    make(Path(sys.argv[1]))
