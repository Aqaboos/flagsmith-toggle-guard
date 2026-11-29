"""Rehearse one synthetic checkout incident without pasting lab keys into an agent."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from checkout import FLAG


ROOT = Path(__file__).resolve().parents[1]
LAB_URL = "http://127.0.0.1:18984"


def invoke(argv, expected=0, env=None):
    result = subprocess.run(argv, cwd=ROOT, env=env, capture_output=True,
                            text=True, timeout=120)
    if result.returncode != expected:
        # Never echo argv or arbitrary child diagnostics containing fixture credentials.
        if "guard.py" in " ".join(str(arg) for arg in argv[:2]):
            message = result.stderr.strip()
            if message.startswith("toggle-guard: "):
                raise SystemExit(message)
        raise SystemExit(f"{Path(argv[0]).name} exited {result.returncode}; expected {expected}.")
    return result.stdout.strip()


def smoke(environment, expected_code):
    output = invoke([sys.executable, "demo/checkout.py", "--environment", environment],
                    expected=expected_code)
    print(output, flush=True)
    return json.loads(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, default=Path(os.getenv("TOGGLE_GUARD_RUN_DIR", ".local/incident")),
                        help="Private directory holding a freshly provisioned lab.json.")
    parser.add_argument("--cli", default=os.getenv("TOGGLE_GUARD_CLI", "flagsmith"),
                        help="Path to Flagsmith CLI v2.0.0.")
    actions = parser.add_subparsers(dest="action", required=True)
    review = actions.add_parser("review")
    review.add_argument("--incident", required=True)
    execute = actions.add_parser("apply")
    execute.add_argument("--approve", required=True, help="Digest explicitly supplied by the operator.")
    args = parser.parse_args()
    run = args.run_dir.resolve()
    lab = json.loads((run / "lab.json").read_text(encoding="utf-8"))
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith("FLAGSMITH_")}
    env["FLAGSMITH_API_KEY_127_0_0_1_18984"] = lab["lab_key"]
    guard = [sys.executable, "toggle-guard/scripts/guard.py", "--cli", args.cli,
             "--url", LAB_URL, "--project", str(lab["project"]),
             "--environment", lab["environment"], "--feature", FLAG]
    plan = str(run / "plan.json")
    audit = run / "audit.jsonl"
    if args.action == "review":
        source = (ROOT / "demo/checkout.py").read_text(encoding="utf-8")
        trace = ("FLAG =", 'if target["enabled"]', "gateway timeout", "order accepted")
        for number, line in enumerate(source.splitlines(), start=1):
            if any(fragment in line for fragment in trace):
                print(f"demo/checkout.py:{number}:{line}", flush=True)
        observed = smoke(lab["environment"], 1)
        if observed.get("path") != "expedited" or observed.get("checkout") != "failed":
            raise SystemExit("The expected synthetic incident was not reproduced.")
        print(invoke(guard + ["plan", "--incident", args.incident, "--plan", plan], env=env),
              flush=True)
        return
    print(invoke(guard + ["apply", "--plan", plan, "--approve", args.approve,
                          "--audit", str(audit)], env=env), flush=True)
    smoke(lab["environment"], 0)
    for line in audit.read_text(encoding="utf-8").splitlines():
        print(json.dumps({"event": json.loads(line)["event"]}, separators=(",", ":")))


if __name__ == "__main__":
    main()
