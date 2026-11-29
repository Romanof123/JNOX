"""Host controls for the signed IPC policy compiler and public inspection path."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import service_policy as policy


def manifest():
    apps = [{"name": name, "slot": i, "elf_sha256": hashlib.sha256(name.encode()).hexdigest()}
            for i, name in enumerate(("alpha", "beta", "echo"))]
    raw = {"schema": 1, "apps": apps, "ipc_ceiling": [[0, 2], [1, 2]]}
    canonical = json.dumps(raw, sort_keys=True, separators=(",", ":")).encode("ascii")
    return {**raw, "manifest_sha256": hashlib.sha256(canonical).hexdigest()}


class ServicePolicy(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "manifest.json"
        self.path.write_text(json.dumps(manifest()))
        self.ids = policy.Identities.load(self.path)

    def test_named_permissions_and_deny_by_default(self):
        self.assertEqual(policy.parse_text("version 1\ngeneration 2\n", self.ids), (2, set()))
        text = "version 1\ngeneration 1\nallow alpha echo call\nallow beta echo call # app two"
        generation, grants = policy.parse_text(text, self.ids)
        wire = policy.encode(generation, grants, self.ids)
        self.assertEqual(len(wire), 64)
        self.assertEqual(wire[:16], b"JNXIPCG1\x01\0\x01\0" + bytes(4))
        self.assertEqual(wire[16:24], bytes([1]) + bytes(7))
        self.assertEqual(wire[24:56], self.ids.digest)
        self.assertEqual(wire[56:], bytes([4, 4, 0]) + bytes(5))

    def test_source_errors_and_unknown_permissions(self):
        for source in ("", "version 2", "version 1\ngeneration 0", "version 1\ngeneration -2",
                       "version 1\ngeneration 18446744073709551616"):
            with self.subTest(source=source), self.assertRaises(ValueError):
                policy.parse_text(source, self.ids)
        for rule in ("allow anonymous echo call", "allow alpha missing call", "allow alpha beta call",
                     "allow alpha echo write", "allow alpha echo call\nallow alpha echo call",
                     "allow alpha echo call extra", "version 1", "generation 2"):
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                policy.parse_text("version 1\ngeneration 1\n" + rule, self.ids)

    def test_manifest_identity_and_parser_rejections(self):
        for change in ("changed-digest", "duplicate-name", "slot", "invalid-name", "duplicate-route", "schema"):
            data = manifest()
            if change == "changed-digest":
                data["apps"][0]["elf_sha256"] = "0" * 64
            elif change == "duplicate-name":
                data["apps"][0]["name"] = "beta"
            elif change == "slot":
                data["apps"][0]["slot"] = False
            elif change == "invalid-name":
                data["apps"][0]["name"] = "*"
            elif change == "duplicate-route":
                data["ipc_ceiling"].append([0, 2])
            else:
                data["schema"] = True
            self.path.write_text(json.dumps(data))
            with self.subTest(change=change), self.assertRaises(ValueError):
                policy.Identities.load(self.path)
        self.path.write_text('{"schema":1,"schema":2}')
        with self.assertRaisesRegex(ValueError, "duplicate JSON"):
            policy.Identities.load(self.path)

    def test_public_authentication_and_signed_semantic_checks(self):
        private = self.root / "temporary.pem"
        policy.openssl("genpkey", "-algorithm", "ED25519", "-out", private)
        public = policy.public_part(private)
        body = policy.encode(2, {(1, 2)}, self.ids)
        blob = policy.sign(body, private)
        artifact = self.root / "policy.bin"
        artifact.write_bytes(blob)
        self.assertEqual(policy.verified_policy(artifact, public, self.ids), (2, {(1, 2)}))
        for label, input_bytes in (("unsigned", body), ("truncated", blob[:-1]),
                                   ("tampered", blob[:56] + b"\x04" + blob[57:]),
                                   ("bad-signature", blob[:-1] + bytes([blob[-1] ^ 1]))):
            artifact.write_bytes(input_bytes)
            with self.subTest(label=label), self.assertRaises(ValueError):
                policy.verified_policy(artifact, public, self.ids)
        for offset, value in ((59, 1), (24, body[24] ^ 1), (56, 1), (56, 128), (16, 0)):
            altered = bytearray(body)
            altered[offset] = value
            artifact.write_bytes(policy.sign(bytes(altered), private))
            with self.subTest(offset=offset, value=value), self.assertRaises(ValueError):
                policy.verified_policy(artifact, public, self.ids)


if __name__ == "__main__":
    unittest.main()
