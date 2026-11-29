#!/usr/bin/env python3
"""Plan, approve and verify a default-off change in a loopback Flagsmith lab."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import urlsplit


FLAG_FIELDS = "{feature,type,enabled,value,segment_overrides,identity_overrides}"


class GuardError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise GuardError(message)


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


def digest(data):
    return hashlib.sha256(canonical(data).encode()).hexdigest()


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save_once(path, data):
    with Path(path).open("x", encoding="utf-8") as stream:
        stream.write(canonical(data) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


class Flagsmith:
    def __init__(self, args, config_path):
        url = urlsplit(args.url)
        require(url.scheme == "http" and url.hostname == "127.0.0.1"
                and url.port is not None and url.netloc == f"127.0.0.1:{url.port}"
                and not (url.path or url.query or url.fragment),
                "Use a disposable Flagsmith lab at http://127.0.0.1:PORT.")
        require(args.project > 0 and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", args.feature),
                "Provide a positive project ID and an exact feature name.")
        require(re.fullmatch(r"[A-Za-z0-9_-]{8,128}", args.environment),
                "Provide the lab client-side SDK key.")
        self.target = {
            "url": args.url,
            "project": args.project,
            "environment_sha256": digest(args.environment),
            "feature": args.feature,
        }
        credential = f"FLAGSMITH_API_KEY_127_0_0_1_{url.port}"
        require(os.environ.get(credential), f"Set the lab credential in {credential}.")
        self.env = {key: value for key, value in os.environ.items()
                    if not key.upper().startswith("FLAGSMITH_")}
        self.env[credential] = os.environ[credential]
        self.env["FLAGSMITH_ENVIRONMENT"] = args.environment
        self.env["NO_PROXY"] = "127.0.0.1"
        self.command = [
            args.cli, "--no-input", "--api-url", args.url,
            "--sdk-api-url", args.url,
            "--config-path", str(config_path), "--project", str(args.project),
        ]
        self.feature = args.feature
        self.project = args.project
        self.environment = args.environment

    def call(self, *command, jq=None):
        argv = self.command + list(command)
        if jq:
            argv += ["--jq", jq]
        try:
            result = subprocess.run(argv, env=self.env, capture_output=True,
                                    text=True, timeout=25, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise GuardError(f"CLI unavailable or timed out during {' '.join(command[:2])}.") from exc
        require(result.returncode == 0,
                f"CLI failed during {' '.join(command[:2])} (exit {result.returncode}).")
        if jq:
            try:
                return json.loads(result.stdout)
            except ValueError as exc:
                raise GuardError("CLI returned invalid JSON.") from exc

    def snapshot(self):
        project = self.call("project", "get", str(self.project), jq="{id,name,enable_dynamo_db}")
        require(isinstance(project, dict) and project.get("id") == self.project
                and project.get("enable_dynamo_db") is False
                and isinstance(project.get("name"), str),
                "Only self-hosted Core projects with known override counts are supported.")
        env = self.call("environment", "get", self.environment,
                        jq="{id,name,project}")
        require(isinstance(env, dict) and env.get("project") == self.project
                and type(env.get("id")) is int and isinstance(env.get("name"), str),
                "Environment ownership could not be confirmed.")
        feature = self.call("feature", "get", self.feature, jq="{id,name}")
        require(isinstance(feature, dict) and feature.get("name") == self.feature
                and type(feature.get("id")) is int and feature["id"] > 0,
                "Immutable feature ID could not be confirmed.")
        flag = self.call("flag", "get", str(feature["id"]), jq=FLAG_FIELDS)
        require(isinstance(flag, dict) and flag.get("feature") == self.feature
                and flag.get("type") == "standard" and type(flag.get("enabled")) is bool
                and "value" in flag, "Exact standard flag could not be confirmed.")
        for field in ("segment_overrides", "identity_overrides"):
            require(type(flag.get(field)) is int and flag[field] == 0,
                    f"Cannot disable a default with unknown or nonzero {field}.")
        resolved = self.call("evaluate", self.feature, jq="{name,enabled,value}")
        require(isinstance(resolved, dict) and resolved.get("name") == self.feature
                and resolved.get("enabled") is flag["enabled"]
                and "value" in resolved and digest(resolved["value"]) == digest(flag["value"]),
                "Management and anonymous SDK results disagree.")
        flag["value_sha256"] = digest(flag.pop("value"))
        return {**env, **flag, "project_name": project["name"], "feature_id": feature["id"]}

    def disable(self, feature_id):
        self.call("flag", "update", str(feature_id), "--disable", "--yes")


def plan(args, api):
    before = api.snapshot()
    if not before["enabled"]:
        print(canonical({"status": "already_disabled", "feature": api.feature}))
        return
    review = {
        "schema": 1, "created_at": timestamp(), "target": api.target,
        "incident": args.incident, "before": before, "plan_path": str(Path(args.plan).resolve()),
        "change": "disable environment default",
    }
    approval = digest(review)
    save_once(args.plan, review)
    print(canonical({
        "status": "review_required", "incident": review["incident"],
        "project": api.project, "project_name": before["project_name"], "url": api.target["url"],
        "environment": before["name"], "environment_id": before["id"],
        "feature": api.feature, "feature_id": before["feature_id"], "from": True, "to": False,
        "override_count": 0, "approve": approval,
    }))


def apply(args, api):
    plan_path = Path(args.plan).resolve()
    review = json.loads(plan_path.read_text(encoding="utf-8"))
    require(isinstance(review, dict)
            and review.get("schema") == 1 and review.get("target") == api.target
            and review.get("plan_path") == str(plan_path)
            and review.get("change") == "disable environment default"
            and review.get("before", {}).get("enabled") is True,
            "Plan does not match this exact lab target and operation.")
    require(args.approve == digest(review), "Approval does not match this plan.")
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(review["created_at"])).total_seconds()
    require(0 <= age <= 900, "Plan expired. Generate a fresh plan.")
    consumed = plan_path.with_name(plan_path.name + ".used")
    require(not consumed.exists(), "Plan was already consumed. Generate a fresh plan.")
    current = api.snapshot()
    require(current == review["before"], "Target state changed. Generate a fresh plan.")
    expected = {**current, "enabled": False}
    attempt = {
        "event": "change_attempted", "at": timestamp(),
        "incident": review["incident"], "approval": args.approve, "before": current,
        "target": api.target,
    }
    save_once(consumed, {"approval": args.approve, "at": attempt["at"]})
    save_once(args.audit, attempt)
    try:
        api.disable(current["feature_id"])
        observed = api.snapshot()
        require(observed == expected, "Unexpected state after write.")
    except GuardError as exc:
        with Path(args.audit).open("a", encoding="utf-8") as stream:
            stream.write(canonical({"event": "verification_required", "at": timestamp()}) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        raise GuardError(f"{exc} Read current state manually before attempting another write.") from exc
    with Path(args.audit).open("a", encoding="utf-8") as stream:
        stream.write(canonical({"event": "flag_verified", "at": timestamp(),
                                "management_and_sdk": observed}) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    print(canonical({"status": "flag_verified", "enabled": False, "feature": api.feature}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", default="flagsmith")
    parser.add_argument("--url", required=True)
    parser.add_argument("--project", type=int, required=True)
    parser.add_argument("--environment", required=True)
    parser.add_argument("--feature", required=True)
    actions = parser.add_subparsers(dest="action", required=True)
    review = actions.add_parser("plan")
    review.add_argument("--incident", required=True)
    review.add_argument("--plan", required=True)
    execute = actions.add_parser("apply")
    execute.add_argument("--plan", required=True)
    execute.add_argument("--approve", required=True)
    execute.add_argument("--audit", required=True)
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory(prefix="toggle-guard-") as temp:
            config_path = Path(temp) / "flagsmith.json"
            config_path.write_text("{}", encoding="utf-8")
            api = Flagsmith(args, config_path)
            if args.action == "plan":
                require(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", args.incident),
                        "Provide a short incident reference without private text.")
                plan(args, api)
            else:
                apply(args, api)
    except (GuardError, ValueError, OSError, AttributeError, KeyError, TypeError) as exc:
        parser.exit(1, "toggle-guard: " + str(exc) + "\n")


if __name__ == "__main__":
    main()
