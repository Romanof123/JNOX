"""Compile and review named permissions for the native signed IPC policy profile."""
import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
from struct import Struct
import subprocess
import tempfile


MAX_GENERATION = (1 << 64) - 1
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,30}", re.ASCII)
HEX_DIGEST = re.compile(r"[0-9a-f]{64}", re.ASCII)
BODY = Struct("<8sHH4sQ32s3B5s")
MAGIC = b"JNXIPCG1"
ED25519_SPKI = bytes.fromhex("302a300506032b6570032100")


def read_small(path, limit):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{path}: input exceeds {limit} bytes")
    return data


def unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


@dataclass
class Identities:
    names: tuple
    ceiling: frozenset
    digest: bytes

    @classmethod
    def load(cls, path):
        data = json.loads(read_small(path, 65536).decode("ascii"), object_pairs_hook=unique_object)
        if not isinstance(data, dict) or type(data.get("schema")) is not int or data["schema"] not in (1, 2):
            raise ValueError("unknown identity manifest schema")
        fields = {"schema", "apps", "ipc_ceiling", "manifest_sha256"}
        if data["schema"] == 2:
            fields.add("audit_reader_slot")
            if type(data.get("audit_reader_slot")) is not int or data["audit_reader_slot"] not in (0, 1, 2):
                raise ValueError("invalid audit observer slot")
        if set(data) != fields:
            raise ValueError("unexpected identity manifest fields")
        apps = data["apps"]
        if not isinstance(apps, list) or len(apps) != 3:
            raise ValueError("expected exactly three ordered package applications")
        names = []
        for slot, app in enumerate(apps):
            if not isinstance(app, dict) or set(app) != {"name", "slot", "elf_sha256"}:
                raise ValueError(f"slot {slot}: unexpected identity fields")
            name = app["name"]
            if (type(app["slot"]) is not int or app["slot"] != slot or not isinstance(name, str)
                    or not NAME.fullmatch(name) or name in names):
                raise ValueError(f"slot {slot}: invalid name, duplicate name or mismatched slot")
            if not isinstance(app["elf_sha256"], str) or not HEX_DIGEST.fullmatch(app["elf_sha256"]):
                raise ValueError(f"slot {slot}: invalid ELF digest")
            names.append(name)
        routes = data["ipc_ceiling"]
        if not isinstance(routes, list):
            raise ValueError("expected an array of immutable IPC ceiling routes")
        ceiling = set()
        for route in routes:
            if (not isinstance(route, list) or len(route) != 2
                    or any(type(slot) is not int or not 0 <= slot < len(names) for slot in route)
                    or route[0] == route[1] or tuple(route) in ceiling):
                raise ValueError("invalid or duplicate IPC ceiling route")
            ceiling.add(tuple(route))
        if routes != [[0, 2], [1, 2]]:
            raise ValueError("unsupported v1 package ceiling; expected slots 0 and 1 to service 2")
        bound = {key: data[key] for key in fields - {"manifest_sha256"}}
        digest = sha256(json.dumps(bound, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")).digest()
        if data["manifest_sha256"] != digest.hex():
            raise ValueError("identity manifest digest mismatch")
        return cls(tuple(names), frozenset(ceiling), digest)


def parse_text(source, identities):
    generation = None
    header = False
    grants = set()
    for line, raw in enumerate(source.splitlines(), 1):
        words = raw.partition("#")[0].split()
        if not words:
            continue
        if not header:
            if words != ["version", "1"]:
                raise ValueError(f"line {line}: expected version 1")
            header = True
        elif generation is None:
            if (len(words) != 2 or words[0] != "generation" or not re.fullmatch(r"[1-9][0-9]{0,19}", words[1])
                    or int(words[1]) > MAX_GENERATION):
                raise ValueError(f"line {line}: expected generation in 1..{MAX_GENERATION}")
            generation = int(words[1])
        else:
            if len(words) != 4 or words[0] != "allow" or words[3] != "call":
                raise ValueError(f"line {line}: expected allow APP SERVICE call")
            client, service = words[1:3]
            for name in (client, service):
                if name not in identities.names:
                    raise ValueError(f"line {line}: unknown package name {name!r}")
            route = identities.names.index(client), identities.names.index(service)
            if route not in identities.ceiling:
                raise ValueError(f"line {line}: {client} to {service} exceeds the package IPC ceiling")
            if route in grants:
                raise ValueError(f"line {line}: duplicate permission")
            grants.add(route)
    if generation is None:
        raise ValueError("missing version or generation")
    return generation, grants


def encode(generation, grants, identities):
    masks = [0] * len(identities.names)
    for src, dst in grants:
        masks[src] |= 1 << dst
    return BODY.pack(MAGIC, 1, 1, bytes(4), generation, identities.digest, *masks, bytes(5))


def openssl(*args):
    result = subprocess.run(["openssl", *map(str, args)], capture_output=True)
    if result.returncode:
        detail = (result.stderr or result.stdout).decode(errors="replace").strip()
        raise ValueError(f"OpenSSL {args[0]} failed: {detail}")
    return result.stdout


def public_part(private_key):
    der = openssl("pkey", "-in", private_key, "-pubout", "-outform", "DER")
    if len(der) != len(ED25519_SPKI) + 32 or not der.startswith(ED25519_SPKI):
        raise ValueError("signing requires an Ed25519 private key")
    return der[len(ED25519_SPKI):]


def verify_signature(body, signature, public_key):
    if len(public_key) != 32 or len(signature) != 64:
        raise ValueError("expected a 32-byte public key and 64-byte Ed25519 signature")
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        message, sig, pub = (folder / name for name in ("body", "signature", "public.der"))
        message.write_bytes(body)
        sig.write_bytes(signature)
        pub.write_bytes(ED25519_SPKI + public_key)
        openssl("pkeyutl", "-verify", "-rawin", "-pubin", "-keyform", "DER", "-inkey", pub,
                "-in", message, "-sigfile", sig)


def sign(body, private_key):
    public = public_part(private_key)
    with tempfile.TemporaryDirectory() as temp:
        message = Path(temp) / "body"
        message.write_bytes(body)
        signature = openssl("pkeyutl", "-sign", "-rawin", "-inkey", private_key, "-in", message)
    verify_signature(body, signature, public)
    return body + signature


def verified_policy(path, public, identities):
    envelope = read_small(path, 128)
    if len(envelope) != 128:
        raise ValueError(f"{path}: expected exactly 128 signed bytes")
    body = envelope[:BODY.size]
    verify_signature(body, envelope[BODY.size:], public)
    magic, schema, algorithm, reserved, generation, binding, *tail = BODY.unpack(body)
    if (magic, schema, algorithm, reserved, tail[3]) != (MAGIC, 1, 1, bytes(4), bytes(5)):
        raise ValueError(f"{path}: invalid signed policy header")
    if binding != identities.digest or generation < 1:
        raise ValueError(f"{path}: wrong identity manifest or invalid generation")
    grants = set()
    for src, mask in enumerate(tail[:3]):
        for dst in range(8):
            if mask & (1 << dst):
                if (src, dst) not in identities.ceiling:
                    raise ValueError(f"{path}: signed permission exceeds the package ceiling")
                grants.add((src, dst))
    return generation, grants


def save(path, content, inputs):
    if path.resolve() in (input_path.resolve() for input_path in inputs):
        raise ValueError("output path aliases an input")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export-public", help="extract the 32-byte public verification key")
    export.add_argument("--private-key", required=True, type=Path)
    export.add_argument("--out", required=True, type=Path)
    compile_cmd = commands.add_parser("compile", help="validate and sign a named text policy")
    compile_cmd.add_argument("source", type=Path)
    compile_cmd.add_argument("--manifest", required=True, type=Path)
    compile_cmd.add_argument("--private-key", required=True, type=Path)
    compile_cmd.add_argument("--out", required=True, type=Path)
    inspect = commands.add_parser("inspect", help="verify an artifact and print its named permissions")
    inspect.add_argument("artifact", type=Path)
    compare = commands.add_parser("diff", help="verify two artifacts and print permissions removed and added")
    compare.add_argument("before", type=Path)
    compare.add_argument("after", type=Path)
    for command in (inspect, compare):
        command.add_argument("--manifest", required=True, type=Path)
        command.add_argument("--public-key", required=True, type=Path, help="trusted raw 32-byte Ed25519 key")
    args = parser.parse_args()
    try:
        if args.command == "export-public":
            save(args.out, public_part(args.private_key), [args.private_key])
            return
        identities = Identities.load(args.manifest)
        if args.command == "compile":
            text = read_small(args.source, 65536).decode("ascii")
            generation, grants = parse_text(text, identities)
            artifact = sign(encode(generation, grants, identities), args.private_key)
            save(args.out, artifact, [args.source, args.private_key, args.manifest])
            return
        public = read_small(args.public_key, 32)
        if args.command == "inspect":
            generation, grants = verified_policy(args.artifact, public, identities)
            print(f"manifest_sha256 {identities.digest.hex()}")
            print(f"generation {generation}")
            for src, dst in sorted(grants):
                print(f"allow {identities.names[src]} {identities.names[dst]} call")
        else:
            old, left = verified_policy(args.before, public, identities)
            new, right = verified_policy(args.after, public, identities)
            print(f"generation {old} -> {new}")
            for change, routes in (("-", left - right), ("+", right - left)):
                for src, dst in sorted(routes):
                    print(f"{change} allow {identities.names[src]} {identities.names[dst]} call")
    except (ValueError, OSError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()
