import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from native_policy_package import emit_identities


class PolicyPackageTests(unittest.TestCase):
    def test_real_packager_rejects_incompatible_authorities_and_bad_identities(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            pubkey = path / "public"
            pubkey.write_bytes(bytes(32))
            args = [sys.executable, str(Path(__file__).with_name("build_native_el0.py")),
                    "--out", str(path / "bundle"), "--policy", "fifo", "--elf", "a", "--peer-elf", "b",
                    "--peer-elf", "c", "--ipc-route", "0:2", "--ipc-route", "1:2", "--policy-pubkey", str(pubkey)]
            cases = [("alpha", ["--pipes"], "excludes"), ("alpha", ["--ipc-route", "2:0"], "ceilings"),
                     ("beta", [], "unique ASCII"), ("alpha", ["--policy-generation-floor", "0"], "positive u64")]
            for name, extra, error in cases:
                with self.subTest(error=error):
                    proc = subprocess.run(args + ["--policy-app-name", name, "--policy-app-name", "beta",
                                          "--policy-app-name", "echo", *extra], capture_output=True, text=True)
                    self.assertEqual(proc.returncode, 2)
                    self.assertIn(error, proc.stderr)
                    self.assertFalse((path / "bundle").exists())

    def test_manifest_commits_names_slots_digests_and_ceilings(self):
        from argparse import Namespace
        args = Namespace(policy_app_name=["alpha", "beta", "echo"], ipc_route=[(1, 2), (0, 2)], policy_audit=None)
        slots = [{"slot": i, "elf_sha256": str(i) * 64} for i in range(3)]
        with tempfile.TemporaryDirectory() as tmp:
            env = {}
            emit_identities(Path(tmp), args, slots, (b"k" * 32, 2), env)
            manifest = json.loads((Path(tmp) / "policy-identities.json").read_text())
            normal_digest = env["JNOX_IPC_POLICY_IDENTITIES"]
            self.assertNotIn("JNOX_IPC_POLICY_AUDIT_READER", env)
            args.policy_audit = 0
            audit_env = {}
            observed = emit_identities(Path(tmp), args, slots, (b"k" * 32, 2), audit_env)
            from service_policy import Identities
            bound = Identities.load(Path(tmp) / "policy-identities.json")
            self.assertEqual(bound.digest.hex(), observed["identity_sha256"])
            self.assertNotEqual(bound.digest.hex(), normal_digest)
            self.assertEqual(audit_env["JNOX_IPC_POLICY_AUDIT_READER"], "0")
        recorded = manifest.pop("manifest_sha256")
        self.assertEqual(manifest["ipc_ceiling"], [[0, 2], [1, 2]])
        self.assertEqual(manifest["apps"][1], {"name": "beta", "slot": 1, "elf_sha256": "1" * 64})
        self.assertEqual(recorded, hashlib.sha256(json.dumps(manifest, separators=(",", ":"), sort_keys=True).encode()).hexdigest())
        self.assertEqual(env["JNOX_IPC_POLICY_IDENTITIES"], recorded)


if __name__ == "__main__":
    unittest.main()
