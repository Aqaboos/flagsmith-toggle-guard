"""Create a fresh, disposable Flagsmith fixture and write its keys privately."""

import argparse
import json
import os
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wsl", action="store_true", help="Use Docker in WSL Ubuntu.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    command = ["wsl", "-d", "Ubuntu", "--"] if args.wsl else []
    command += ["docker", "compose", "-f", "demo/compose.yaml", "exec", "-T",
                "flagsmith", "flagsmith", "shell", "--no-imports", "-c",
                "import sys; exec(sys.stdin.read())"]
    with open(args.output, "x", encoding="utf-8",
              opener=lambda path, flags: os.open(path, flags, 0o600)) as output:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=60,
                                input=(ROOT / "demo" / "seed.py").read_bytes())
        if result.returncode:
            raise SystemExit("Lab provisioning failed. Check the isolated Compose service logs.")
        candidates = (line for line in result.stdout.decode().splitlines()
                      if line.startswith('{"project":'))
        credentials = json.loads(next(candidates))
        output.write(json.dumps(credentials) + "\n")
    print("Fresh demo project created. Lab credentials saved to", args.output)


if __name__ == "__main__":
    main()
