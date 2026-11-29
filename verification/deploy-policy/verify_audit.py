"""Compare the operator's real SVC reads with the selected host policy and guest IPC decisions."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

from verify import altered, boot, build, compile_policy, digest, run, tool


def expected(identity, generation, beta_allowed, reason):
    if generation is None:
        rows = ["JNOX IPC POLICY denied", f"POLICY restricted {reason}"]
    else:
        rows = ["JNOX IPC POLICY accepted", f"JNOX IPC POLICY generation={generation}",
                f"POLICY active {generation} 0 {4 if beta_allowed else 0} 0"]
    rows += ["POLICY alpha observer EACCES; peer denials 6", "POLICY beta peer denials 5",
             f"POLICY identity {identity}", "POLICY counters 8 4 11 3", "POLICY echo observer EACCES"]
    for sequence in range(4, 12):
        caller = int(sequence >= 7)
        rows.append(f"POLICY event {sequence} {caller} {1-caller} 21")
    if beta_allowed:
        rows += ["POLICY echo received beta", "POLICY beta echo REPLY", "POLICY after 4 11 3"]
    else:
        rows += ["POLICY beta echo EACCES", "POLICY after 5 12 4"]
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new private output directory")
    parser.add_argument("--generation", type=int, default=13)
    parser.add_argument("--timeout", type=int, default=25)
    args = parser.parse_args()
    if not 2 <= args.generation < (1 << 64) - 1 or not 1 <= args.timeout <= 300:
        parser.error("generation must allow one successor and meet floor 2; timeout must be in 1..300")
    qemu = shutil.which("qemu-system-aarch64")
    if not qemu:
        parser.error("requires qemu-system-aarch64")
    out = args.out.resolve()
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="jnox-audit-key-") as temp:
        signing_key = Path(temp)/"ephemeral.pem"
        public = out / "public.raw"
        run("openssl", "genpkey", "-algorithm", "ED25519", "-out", signing_key)
        tool("export-public", "--private-key", signing_key, "--out", public)
        kernel, _, manifest, frozen, apps = build(out, public, audit=True)
        identity = json.loads(manifest.read_text())["manifest_sha256"]
        beta = compile_policy(out, "permitted", signing_key, manifest, args.generation, ["beta"])
        none = compile_policy(out, "no-routes", signing_key, manifest, args.generation + 1, [])
        invalid = altered(out, beta, "invalid-signature", 127)
        for path, generation, grants in [(beta,args.generation,["allow beta echo call"]),
                                         (none,args.generation+1,[])]:
            inspection = tool("inspect", path, "--manifest", manifest, "--public-key", public).splitlines()
            if inspection != [f"manifest_sha256 {identity}", f"generation {generation}", *grants]:
                raise ValueError("selected host artifact disagrees with the expected policy")
    campaigns = [
        ("operator-permitted", beta, args.generation, True, 0),
        ("operator-no-route", none, args.generation+1, False, 0),
        ("missing-input", None, None, False, 1),
        ("authentication-failed", invalid, None, False, 5),
    ]
    results = []
    for name, artifact, generation, allowed, reason in campaigns:
        receipt = boot(qemu, kernel, frozen, out/"installed.policy", out/name, name, artifact,
                       generation, ["beta"] if allowed else [], args.timeout,
                       observations=expected(identity, generation, allowed, reason))
        results.append(receipt)
        print(f"PASS {name}", flush=True)
    (out/"result.json").write_text(json.dumps({
        "source":run("git", "rev-parse", "HEAD").strip(), "qemu":run(qemu, "--version").splitlines()[0],
        "package_identity":identity, "kernel_sha256":digest(kernel), "apps":apps, "boots":results,
    }, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
