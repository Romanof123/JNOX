"""Check production and primary-loss link receipts at the resident packager boundary."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "resident"))
from runtime_image import from_receipt


def run(ordinary, diagnostic):
    results = []
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for source_name, directory in (("ordinary", ordinary), ("primary-loss", diagnostic)):
            for profile in ("ordinary", "primary-loss"):
                target = root / f"{source_name}-{profile}.elf"
                try:
                    image = from_receipt(directory, target, primary_loss=profile == "primary-loss")
                except ValueError as error:
                    if source_name == profile or target.exists():
                        raise
                    results.append(dict(link=source_name, profile=profile, accepted=False, reason=str(error)))
                else:
                    if source_name != profile or not target.is_file():
                        raise ValueError(f"{source_name} link unexpectedly passed {profile} packaging")
                    results.append(dict(link=source_name, profile=profile, accepted=True,
                                        runtime_sha256=image["runtime_sha256"]))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ordinary", type=Path)
    parser.add_argument("diagnostic", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.ordinary, args.diagnostic), indent=2))
