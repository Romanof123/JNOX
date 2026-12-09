"""Drive the JNOX guest GPU probe on Windows, using QEMU in WSL and the Windows GPU."""
import argparse
import hashlib
import importlib
import json
from pathlib import Path
import queue
import re
import subprocess
import threading
import time


def version_matrix():
    cases = []
    for major, minors in [(1, range(6)), (2, range(2)), (3, range(4)), (4, range(7))]:
        for minor in minors:
            profiles = ("core", "compat") if (major, minor) >= (3, 2) else ("default",)
            cases.extend(("gl", major, minor, profile) for profile in profiles)
    cases += [("gles", a, b, "default") for a, b in [(1, 0), (1, 1), (2, 0), (3, 0), (3, 1), (3, 2)]]
    cases += [("vk", 1, minor, "default") for minor in range(5)]
    return cases


DRAW = re.compile(rb"DRAW (gl|gles|vk) ([1-4]) ([0-6]) (core|compat|default) ([0-9a-fA-F]{6}) ([0-9a-fA-F]{6})\r?\n")


def request(line):
    match = DRAW.fullmatch(line)
    if not match:
        raise ValueError(f"malformed GPU request {line[:100]!r}")
    api, major, minor, profile, left, right = (v.decode("ascii") for v in match.groups())
    key = api, int(major), int(minor), profile
    colors = tuple(bytes.fromhex(left)), tuple(bytes.fromhex(right))
    if key not in version_matrix() or colors[0] == colors[1]:
        raise ValueError(f"invalid version, profile or colors: {line!r}")
    return key, colors


def expected(left, right):
    return (bytes([*left, 255]) * 4 + bytes([*right, 255]) * 4) * 8


def wsl_path(path):
    path = Path(path).resolve()
    if not re.fullmatch("[A-Za-z]:", path.drive):
        raise ValueError(f"expected mounted Windows drive: {path}")
    return "/mnt/" + path.drive[0].lower() + path.as_posix()[2:]


def read_requests(pipe, stream):
    try:
        while True:
            line = pipe.readline(128)
            stream.put(line)
            if not line or len(line) >= 128:
                break
    except OSError:
        stream.put(b"")


def verify_screen(frame, rgb, result):
    from PIL import Image

    deadline = time.monotonic() + 10
    while not frame.exists():
        if time.monotonic() > deadline:
            raise TimeoutError("QMP did not publish the captured frame")
        time.sleep(.05)
    with Image.open(frame) as image:
        if image.mode != "RGB" or image.size != (768, 432):
            raise ValueError(f"unexpected framebuffer {image.mode} {image.size}")
        actual = image.tobytes()
        result["scanout_sha256"] = hashlib.sha256(actual).hexdigest()
        if actual != rgb:
            raise ValueError("captured VGA pixels differ from physical GPU readback")
        png = frame.with_suffix(".png")
        image.save(png)
    with Image.open(png) as saved:
        if saved.tobytes() != rgb:
            raise ValueError("PNG roundtrip failed")
    result["matched_pixels"] = len(rgb) // 3
    result["png_sha256"] = hashlib.sha256(png.read_bytes()).hexdigest()


def run(args, result):
    console = args.output / "guest.uart"
    artifacts = [args.kernel, args.apps / "rust.elf", args.apps / "c.elf"]
    result["image_sha256"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in artifacts}
    command = ["wsl.exe", "--exec", "python3", "-B", wsl_path(Path(__file__).with_name("qemu_guest.py")),
               *map(wsl_path, artifacts), wsl_path(console), args.qemu_root]
    frame = args.output / "frame.ppm"
    scene = None
    if args.screen:
        command.extend(["--screen", wsl_path(frame)])
    seen = {}
    palette = set()
    injected = False
    with (args.output / "qemu.stderr").open("wb") as errors, (args.output / "bridge.jsonl").open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors)
        try:
            stream = queue.Queue(maxsize=64)
            reader = threading.Thread(target=read_requests, args=(proc.stdout, stream), daemon=True)
            reader.start()
            while True:
                line = stream.get(timeout=30 if seen else 100)
                if not line:
                    break
                if args.screen and line == b"SCENE gl 4 6 core 768 432\n":
                    if scene is not None or set(seen) != set(version_matrix()):
                        raise ValueError("unexpected scene request")
                    from gl_host import draw_scene
                    version, renderer, scene = draw_scene()
                    result.update(scene_renderer=renderer, scene_version=version,
                                  scene_sha256=hashlib.sha256(scene).hexdigest())
                    proc.stdin.write(scene.hex().encode() + b"\n")
                    proc.stdin.flush()
                    continue
                if args.screen and line == b"PRESENT\n":
                    if scene is None or "matched_pixels" in result:
                        raise ValueError("unexpected present request")
                    verify_screen(frame, scene, result)
                    proc.stdin.write(b"Y")
                    proc.stdin.flush()
                    continue
                key, colors = request(line)
                if key in seen or colors in palette:
                    raise ValueError("repeated version/profile request or repeated color challenge")
                palette.add(colors)
                module = importlib.import_module("vk_host" if key[0] == "vk" else "gl_host")
                entry = dict(request=line.decode().strip())
                try:
                    version, device, pixels = module.draw(*key, *colors)
                except module.Unsupported as exc:
                    response = b"UNSUPPORTED"
                    status = "UNSUPPORTED"
                    entry["reason"] = str(exc)
                except Exception as exc:
                    response = b"ERROR"
                    status = "ERROR"
                    entry["error"] = repr(exc)
                else:
                    if pixels != expected(*colors):
                        raise ValueError(f"{key}: hardware readback differs from guest color request")
                    entry.update(actual_version=version, renderer=device, sha256=hashlib.sha256(pixels).hexdigest())
                    if args.corrupt and not injected:
                        pixels = bytes([pixels[0] ^ 1]) + pixels[1:]
                        injected = True
                        status = "MISMATCH"
                    else:
                        status = "OK"
                    response = b"OK " + pixels.hex().encode()
                entry.update(response=response.decode(), status=status)
                log.write(json.dumps(entry) + "\n")
                log.flush()
                seen[key] = status
                proc.stdin.write(response + b"\n")
                proc.stdin.flush()
            code = proc.wait(timeout=10)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdin.close()
            proc.stdout.close()
    uart = console.read_text(encoding="ascii").splitlines()
    observed = ["GPU " + " ".join(map(str, k)) + " " + s for k, s in seen.items()]
    actual = [line for line in uart if re.match(r"GPU (gl|gles|vk) ", line)]
    result.update(exit_code=code, observed=len(seen), rendered=sum(v == "OK" for v in seen.values()),
                  outcomes={s: list(seen.values()).count(s) for s in sorted(set(seen.values()))})
    if actual != observed or "WAIT 0 CODE 0000000000000000" not in uart:
        raise ValueError("guest pixel verdicts or unprivileged negative control missing")
    if args.corrupt:
        if not injected or code != 35 or "MISMATCH" not in seen.values() or "GPU END" in uart or "JNOX x86_64 READY" in uart:
            raise ValueError("guest failed to reject deliberate pixel corruption")
    else:
        if args.screen and ("matched_pixels" not in result or uart.count("GPU FRAME READY") != 1):
            raise ValueError("missing guest scanout")
        if set(seen) != set(version_matrix()) or code != 33 or "GPU END" not in uart or uart[-1:] != ["JNOX x86_64 READY"]:
            raise ValueError("incomplete guest matrix or unsuccessful guest exit")
        for api in ("gl", "gles", "vk"):
            if not any(k[0] == api and s == "OK" for k, s in seen.items()):
                raise ValueError(f"no hardware draw for {api}")
        if "ERROR" in seen.values():
            raise ValueError("renderer failure")
    result["passed"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernel", required=True, type=Path, help="ELF32 Multiboot image")
    parser.add_argument("--apps", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--qemu-root", required=True, help="WSL path to extracted QEMU usr directory")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--corrupt", action="store_true")
    modes.add_argument("--screen", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    result = dict(passed=False, injected_corruption=args.corrupt)
    try:
        run(args, result)
    except (OSError, RuntimeError, ValueError, queue.Empty, subprocess.TimeoutExpired) as exc:
        result["error"] = repr(exc)
    finally:
        (args.output / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
