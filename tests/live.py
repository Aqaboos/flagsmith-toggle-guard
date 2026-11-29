"""Verify the skill end to end against a freshly seeded disposable Flagsmith lab."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:18984"
FEATURE = "expedited_checkout"


def run(argv, env, expect=0, contains=None):
    result = subprocess.run(argv, env=env, cwd=ROOT, capture_output=True, text=True, timeout=50)
    output = (result.stdout + result.stderr).strip()
    if result.returncode != expect or (contains and contains not in output):
        raise RuntimeError(f"{Path(argv[0]).name} returned {result.returncode}, expected "
                           f"{expect}. Output: {output}")
    return output


def exercise(cli, credentials, scratch):
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith("FLAGSMITH_")}
    env["FLAGSMITH_API_KEY_127_0_0_1_18984"] = credentials["lab_key"]
    env["NO_PROXY"] = "127.0.0.1"
    config = scratch / "flagsmith.json"
    config.write_text("{}", encoding="utf-8")
    project = str(credentials["project"])
    main = credentials["environment"]
    sibling = credentials["comparison_environment"]
    common = [sys.executable, "toggle-guard/scripts/guard.py", "--cli", cli,
              "--url", URL, "--project", project]
    cli_common = [cli, "--api-url", URL, "--sdk-api-url", URL, "--no-input",
                  "--config-path", str(config), "--project", project]

    def guard(feature, environment, *args, **checks):
        return run(common + ["--environment", environment, "--feature", feature, *args],
                   env, **checks)

    def state(feature, environment, expected):
        output = run(cli_common + ["--environment", environment, "evaluate", feature,
                                  "--jq", ".enabled"], env)
        assert json.loads(output) is expected, output

    def checkout(environment, expected):
        return run([sys.executable, "demo/checkout.py", "--environment", environment],
                   env, expect=int(expected == "failed"), contains=f'"checkout":"{expected}"')

    plan_file, audit_file = str(scratch / "plan.json"), str(scratch / "audit.jsonl")
    print(checkout(main, "failed"))
    raw_review = guard(FEATURE, main, "plan", "--incident", "INC-DEMO-07", "--plan", plan_file)
    review = json.loads(raw_review)
    print(raw_review)
    state(FEATURE, main, True)
    guard(FEATURE, main, "apply", "--plan", plan_file,
          "--approve", "0" * 64, "--audit", audit_file, expect=1, contains="Approval does not match")
    guard(FEATURE, sibling, "apply", "--plan", plan_file,
          "--approve", review["approve"], "--audit", audit_file, expect=1, contains="exact lab target")
    assert not Path(audit_file).exists()
    state(FEATURE, main, True)
    print("PASS: plan and rejected approvals caused no write")

    drift_file = str(scratch / "drift.json")
    drift = json.loads(guard("drift_probe", main, "plan",
                             "--incident", "INC-DRIFT", "--plan", drift_file))
    run(cli_common + ["--environment", main, "flag", "update", "drift_probe",
                      "--value", "release-08", "--yes"], env)
    guard("drift_probe", main, "apply", "--plan", drift_file,
          "--approve", drift["approve"], "--audit", audit_file, expect=1, contains="state changed")
    assert not Path(audit_file).exists()
    state("drift_probe", main, True)
    print("PASS: stale plan stopped after configuration drift")

    run(cli_common + ["--environment", main, "flag", "update", "drift_probe", "--enable",
                      "--identifier", "fixture-identity", "--yes"], env)
    override_file = scratch / "override.json"
    guard("drift_probe", main, "plan", "--incident", "INC-OVERRIDE", "--plan",
          str(override_file), expect=1, contains="nonzero identity_overrides")
    assert not override_file.exists()
    print("PASS: a real active identity override blocked the default-only workflow")

    # Test harness simulates explicit approval. The skill requires real operator approval.
    result = guard(FEATURE, main, "apply", "--plan", plan_file, "--approve", review["approve"],
                   "--audit", audit_file, contains='"status":"flag_verified"')
    print(result)
    print(checkout(main, "passed"))
    checkout(sibling, "failed")
    state("unrelated_banner", main, True)
    print("PASS: alternate environment and unrelated flag were unaffected")

    saved = [json.loads(line) for line in Path(audit_file).read_text().splitlines()]
    assert [item["event"] for item in saved] == ["change_attempted", "flag_verified"], saved
    before, after = saved[0]["before"], saved[1]["management_and_sdk"]
    assert before["enabled"] is True and after == {**before, "enabled": False}
    outcome = guard(FEATURE, main, "plan", "--incident", "INC-DEMO-07",
                    "--plan", str(scratch / "already.json"), contains="already_disabled")
    assert not (scratch / "already.json").exists()
    print(outcome)
    print("PASS: audit shows a one-field change and a second plan is a no-op")

    replay_file = str(scratch / "replay-plan.json")
    replay = json.loads(guard("replay_probe", main, "plan", "--incident", "INC-REPLAY",
                              "--plan", replay_file))
    guard("replay_probe", main, "apply", "--plan", replay_file, "--approve", replay["approve"],
          "--audit", str(scratch / "replay-first.jsonl"), contains='"status":"flag_verified"')
    run(cli_common + ["--environment", main, "flag", "update", "replay_probe",
                      "--enable", "--yes"], env)
    guard("replay_probe", main, "apply", "--plan", replay_file, "--approve", replay["approve"],
          "--audit", str(scratch / "replay.jsonl"), expect=1, contains="already consumed")
    state("replay_probe", main, True)
    print("PASS: replay was blocked after the lab independently re-enabled the flag")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--lab", type=Path, required=True)
    args = parser.parse_args()
    credentials = json.loads(args.lab.read_text(encoding="utf-8"))
    with TemporaryDirectory() as temp:
        exercise(str(args.cli.resolve()), credentials, Path(temp))


if __name__ == "__main__":
    main()
