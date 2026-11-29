"""Immutable package identities and installation ceiling for the boot-policy profile."""
import hashlib
import json
import re


def policy_options(parser, args):
    if args.policy_pubkey is None:
        if args.policy_app_name or args.policy_generation_floor is not None or args.policy_audit is not None:
            parser.error("policy identity options require --policy-pubkey")
        return None
    allowed = {"out", "board", "kernel_profile", "elf", "peer_elf", "policy", "priority",
               "peer_priority", "ipc_route", "console_write", "policy_app_name", "policy_pubkey",
               "policy_generation_floor", "policy_audit"}
    conflicts = [action.option_strings[0] for action in parser._actions
                 if action.dest not in allowed and hasattr(args, action.dest)
                 and getattr(args, action.dest) != action.default]
    if conflicts:
        parser.error("external IPC policy excludes " + ", ".join(conflicts))
    if (args.board not in (None, "virt") or args.policy != ["fifo"] or not args.elf
            or len(args.peer_elf) != 2 or sorted(args.ipc_route) != [(0, 2), (1, 2)]):
        parser.error("external IPC policy requires virt FIFO, three ELFs and ceilings 0:2 and 1:2")
    names = args.policy_app_name
    if (len(names) != 3 or len(set(names)) != 3
            or any(re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,30}", name) is None for name in names)):
        parser.error("supply three unique ASCII --policy-app-name identities in slot order")
    floor = 1 if args.policy_generation_floor is None else args.policy_generation_floor
    if not 1 <= floor < 1 << 64:
        parser.error("--policy-generation-floor must be a positive u64")
    try:
        with args.policy_pubkey.open("rb") as stream:
            key = stream.read(33)
    except OSError as error:
        parser.error(f"cannot load --policy-pubkey: {error}")
    if len(key) != 32:
        parser.error("--policy-pubkey needs exactly 32 raw Ed25519 public-key bytes")
    return key, floor


def emit_identities(out, args, slots, trust, env):
    apps = [{"name": name, "slot": slot["slot"], "elf_sha256": slot["elf_sha256"]}
            for name, slot in zip(args.policy_app_name, slots, strict=True)]
    identity = {"schema": 1, "apps": apps, "ipc_ceiling": sorted(args.ipc_route)}
    if args.policy_audit is not None:
        identity.update(schema=2, audit_reader_slot=args.policy_audit)
        env["JNOX_IPC_POLICY_AUDIT_READER"] = str(args.policy_audit)
    encoded = json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    digest = hashlib.sha256(encoded).hexdigest()
    key, floor = trust
    name = "policy-identities.json"
    (out / name).write_text(json.dumps({**identity, "manifest_sha256": digest}, indent=2) + "\n", encoding="ascii")
    env.update(JNOX_IPC_POLICY_PUBKEY=key.hex(), JNOX_IPC_POLICY_IDENTITIES=digest,
               JNOX_IPC_POLICY_FLOOR=str(floor))
    return {"identity_file": name, "identity_sha256": digest, "public_key_sha256": hashlib.sha256(key).hexdigest(),
            "generation_floor": floor, "fw_cfg_file": "opt/org.jnox/ipc-policy"}
