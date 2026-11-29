"""Identity checks shared by the primary-loss fixture builder and its consumers."""
import hashlib
import json
from pathlib import Path
import subprocess

KIND = "xwayland-primary-loss-v1"
SYMBOL = "jnox_xwl_lock_loss_witness"
TARGET = "hw/xwayland/Xwayland"
FIXTURE = Path(__file__).resolve().parents[1] / "primary-loss"
BASE_ELF = "6e1b881d7682b2e8e0af9b7ef76e24794fc0022392b129dc85dd96571fa77d91"
OS_ARCHIVE = "e4cca1e65223b687464c214d46451eb8dcc7f30a581433fc3c374fb09a87b889"
RELEASE = "737e612ca36bbdf415a911644eb7592cf9389846847b47fa46dc705bd754d2d7"
SOURCES = {"os/utils.c": "c7256b7f54fe4c128865b6cc586c36f9173e7cb703246e6bd8e165a190242346",
           "hw/xwayland/xwayland-window.c": "bd8525f75f19450a412c614fdacaae7d90267acf720d2f1058da3cb594e05dd8"}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def symbol_rows(elf):
    symbols = subprocess.check_output(["llvm-nm", "-P", "--defined-only", elf], text=True)
    return [row.split() for row in symbols.splitlines() if row.split()[:1] == [SYMBOL]]


def has_fixture_symbol(elf):
    return bool(symbol_rows(elf))


def validate_record(record, elf):
    from runtime_image import layout
    expected = {"kind": KIND, "canonical_elf_sha256": BASE_ELF, "baseline_relink_sha256": BASE_ELF,
                "os_archive_sha256": OS_ARCHIVE, "release_sha256": RELEASE, "source_sha256": SOURCES,
                "patch_sha256": digest(FIXTURE / "fixture.patch"),
                "witness_source_sha256": digest(FIXTURE / "fixture.h")}
    if not isinstance(record, dict) or any(record.get(k) != v for k, v in expected.items()):
        raise ValueError("unexpected primary-loss diagnostic provenance")
    rows = symbol_rows(elf)
    if len(rows) != 1 or len(rows[0]) != 4 or rows[0][1] not in ("b", "B") or int(rows[0][3], 16) != 64:
        raise ValueError("missing or malformed primary-loss witness")
    addr = int(rows[0][2], 16)
    image = layout(elf.read_bytes())
    rw = image["loads"][2]
    if (record.get("server_layout") != image or addr % 8 or
            not rw["va"] + rw["filesz"] <= addr < addr + 64 <= rw["va"] + rw["memsz"] or
            record.get("witness_va") != addr):
        raise ValueError("unexpected primary-loss load image or witness location")
    return record


def validate_fixture(server_dir, elf=None):
    original = server_dir / "xwayland-build" / TARGET
    receipt = server_dir / "primary-loss.json"
    if not receipt.is_file():
        raise ValueError("primary-loss.json is required for the primary-loss diagnostic server")
    record = json.loads(receipt.read_text())
    original_hash = digest(original)
    if ((server_dir / "Xwayland.sha256").read_text().split() != [original_hash, TARGET]
            or original_hash == BASE_ELF or record.get("server_elf_sha256") != original_hash):
        raise ValueError("primary-loss server and link receipt disagree")
    validate_record(record, original)
    if elf is not None and elf != original:
        validate_record(record, elf)
    return record
