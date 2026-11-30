#!/usr/bin/env python3
"""Emit a git-applicable startup-only patch for the archived #388 candidate."""
import argparse
import difflib
from pathlib import Path
import subprocess
import sys

CANDIDATE = "7c9a0d75a9d5a55d9402f1017a762793529e4212"
HOOKS = {
    "kernel/build.rs": [('    let native_image = selector("JNOX_NATIVE_ELF");', "after")],
    "kernel/src/native_el0.rs": [("pub(super) fn run() -> ! {", "before"),
                                  ("pub(super) fn run() -> ! {", "after")],
    "tools/build_native_el0.py": [("    add_kernel_profile(parser)", "after"),
                                  ('    board = args.board or "virt"', "after"),
                                  ("    if args.loan_route:", "before")],
}
NEW = ("kernel/src/native_secondary_startup.rs", "arch/aarch64/native_secondary_startup.S")


def lines_at(repo, rev, path):
    return subprocess.check_output(["git", "-C", repo, "show", f"{rev}:{path}"]).decode().splitlines(True)


def transfer(base, updated, old, hooks):
    edits = []
    for kind, lo, hi, first, last in difflib.SequenceMatcher(None, base, updated, autojunk=False).get_opcodes():
        if kind == "equal":
            continue
        if kind != "insert":
            raise ValueError("the main integration now changes existing lines; review the port")
        anchor, side = hooks[len(edits)]
        anchor += "\n"
        after = int(side == "after")
        if base[lo-after] != anchor or old.count(anchor) != 1:
            raise ValueError(f"hook {anchor.strip()!r} moved or became ambiguous")
        edits.append((old.index(anchor) + after, updated[first:last]))
    if len(edits) != len(hooks):
        raise ValueError("integration hook count changed")
    result = old.copy()
    for pos, content in reversed(edits):
        result[pos:pos] = content
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--main", required=True, type=Path, help="checkout with the reviewed guard")
    parser.add_argument("--base", required=True, help="main revision immediately before the guard")
    parser.add_argument("--candidate", required=True, type=Path, help="checkout containing the pinned candidate")
    args = parser.parse_args()
    patch = []
    for path in HOOKS:
        base = lines_at(args.main, args.base, path)
        updated = (args.main / path).read_text().splitlines(True)
        old = lines_at(args.candidate, CANDIDATE, path)
        result = transfer(base, updated, old, HOOKS[path])
        patch.extend(difflib.unified_diff(old, result, f"a/{path}", f"b/{path}"))
    for path in NEW:
        content = (args.main / path).read_text().splitlines(True)
        patch.extend(difflib.unified_diff([], content, "/dev/null", f"b/{path}"))
    sys.stdout.buffer.write("".join(patch).encode())


if __name__ == "__main__":
    main()
