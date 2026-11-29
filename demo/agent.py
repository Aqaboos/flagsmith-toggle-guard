"""Run the Toggle Guard skill in OpenCode with a local Ollama model and operator approval."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "toggle-guard" / "SKILL.md"
MODEL = "gemma4:e4b"
REVIEW = "python demo/rehearse.py review --incident "
APPLY = "python demo/rehearse.py apply --approve "


def configure(run, allowed_command, ollama_port):
    skill = SKILL.read_text(encoding="utf-8")
    config = {
        "enabled_providers": ["local-ollama"],
        "provider": {"local-ollama": {
            "npm": "@ai-sdk/openai-compatible", "name": "Local Ollama",
            "options": {"baseURL": f"http://127.0.0.1:{ollama_port}/v1"},
            "models": {"gemma4-e4b": {"id": MODEL, "name": "Gemma 4 E4B", "tool_call": True,
                                      "limit": {"context": 4096, "output": 1024}}},
        }},
        "model": "local-ollama/gemma4-e4b", "small_model": "local-ollama/gemma4-e4b",
        "share": "disabled", "autoupdate": False, "compaction": {"auto": False, "prune": False},
        "permission": {"*": "deny", "bash": {"*": "deny", allowed_command: "allow"}},
        "agent": {
            "incident": {
                "mode": "primary", "description": "Runs an approved Flagsmith lab rehearsal.",
                "temperature": 0, "steps": 4,
                "prompt": ("You are a coding agent in an isolated Flagsmith lab. Use the supplied "
                           "credential-isolated command. Follow this complete skill. Do not read "
                           "credentials or edit the project. Report observed facts in concise plain "
                           "text, using no Markdown or math markup.\n\n" + skill),
            },
            "title": {"disable": True}, "summary": {"disable": True},
        },
    }
    path = run / "opencode.json"
    path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    return path


def display_result(output):
    for line in output.strip().splitlines():
        if not line.startswith("{"):
            print(line)
            continue
        data = json.loads(line)
        if data.get("status") == "review_required":
            print(f"PLAN      {data['incident']}   |   {data['status']}")
            print(f"Project   {data['project_name']} ({data['project']})")
            print(f"Env       {data['environment']} ({data['environment_id']})")
            print(f"Feature   {data['feature']} ({data['feature_id']})")
            print(f"Default   {str(data['from']).lower()} -> {str(data['to']).lower()}   |   overrides {data['override_count']}")
            print(f"Digest    {data['approve']}")
        elif "checkout" in data:
            print(f"CHECKOUT  {data['checkout']}   |   {data['path']}   |   {data['reason']}")
        elif data.get("status") == "flag_verified":
            print(f"FLAG      {data['feature']}   |   verified enabled={str(data['enabled']).lower()}")
        elif "event" in data:
            print(f"AUDIT     {data['event']}")
        else:
            print(line)
    sys.stdout.flush()


def run_turn(program, env, run, stage, prompt, command, session=None):
    argv = [program, "run", "--pure", "--agent", "incident", "--model", "local-ollama/gemma4-e4b",
            "--format", "json"]
    argv += ["--session", session] if session else ["--title", "Flagsmith rollback rehearsal"]
    calls = []
    tokens = []
    messages = []
    with (run / f"{stage}.jsonl").open("x", encoding="utf-8") as raw, \
         (run / f"{stage}.stderr").open("x", encoding="utf-8") as err:
        with subprocess.Popen(argv + [prompt], cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=err, encoding="utf-8") as agent:
            for line in agent.stdout:
                raw.write(line)
                raw.flush()
                event = json.loads(line)
                session = event.get("sessionID", session)
                part = event.get("part", {})
                if event["type"] == "tool_use":
                    state = part["state"]
                    actual = state.get("input", {}).get("command")
                    if (actual != command or state.get("status") != "completed"
                            or state.get("metadata", {}).get("exit") != 0):
                        raise SystemExit("The agent command did not match or failed. Inspect the private log.")
                    calls.append(actual)
                    print(f"\n$ {actual}", flush=True)
                    display_result(state["output"])
                elif event["type"] == "text":
                    messages.append(part["text"])
                    print("\nOpenCode\n" + part["text"], flush=True)
                elif event["type"] == "step_finish":
                    tokens.append(part["tokens"])
                elif event["type"] == "error":
                    raise SystemExit("OpenCode reported an error. Inspect the private log.")
            if agent.wait() != 0:
                raise SystemExit("OpenCode exited unsuccessfully. Inspect the private log.")
    if calls != [command] or not session or not messages or not tokens:
        raise SystemExit("Incomplete OpenCode turn. Inspect the private log.")
    if any(type(item.get("total")) is not int or item["total"] <= 0 for item in tokens):
        raise SystemExit("The model provider did not return usable token counters.")
    return session, "\n".join(messages), tokens


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, default=Path(".local/incident"))
    parser.add_argument("--cli", default="flagsmith")
    parser.add_argument("--incident", default="INC-DEMO-07")
    parser.add_argument("--ollama-port", type=int, default=11434)
    args = parser.parse_args()
    run = args.run_dir.resolve()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", args.incident) or not 0 < args.ollama_port < 65536:
        parser.error("Provide a short incident ID and a valid loopback port.")
    if not (run / "lab.json").is_file() or (run / "review.jsonl").exists() or (run / "plan.json").exists():
        parser.error("Provision a fresh run directory containing lab.json.")
    program = shutil.which("opencode")
    if not program:
        parser.error("Install OpenCode and put it on your PATH.")
    npm_exe = Path(program).parent / "node_modules/opencode-ai/bin/opencode.exe"
    if os.name == "nt" and npm_exe.is_file():
        program = str(npm_exe)
    env = {**os.environ, "TOGGLE_GUARD_RUN_DIR": str(run), "TOGGLE_GUARD_CLI": args.cli,
           "OPENCODE_DISABLE_EXTERNAL_SKILLS": "true", "PYTHONIOENCODING": "utf-8"}
    for directory in ("CONFIG", "DATA", "CACHE", "STATE"):
        env[f"XDG_{directory}_HOME"] = str(run / "opencode-home" / directory.lower())
    command = REVIEW + args.incident
    env["OPENCODE_CONFIG"] = str(configure(run, command, args.ollama_port))
    print(f"OpenCode / {MODEL} / local Flagsmith\nIncident {args.incident} / read-only review", flush=True)
    prompt = (f"Investigate the synthetic checkout timeout {args.incident}. Run {command}. In at most "
              "65 words, give the project, environment and feature IDs, true-to-false change, "
              "observed failure, standard fallback, and ask the operator to approve the full digest. Wait.")
    session, review, review_usage = run_turn(program, env, run, "review", prompt, command)
    plan = json.loads((run / "plan.json").read_text(encoding="utf-8"))
    canonical = json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(canonical).hexdigest()
    if digest not in review or (run / "audit.jsonl").exists():
        raise SystemExit("The agent did not present the exact plan for review. Stopping.")
    print("\nOperator decision / paste the reviewed digest to approve, or press Enter to stop.", flush=True)
    approval = input().strip()
    if approval != digest:
        print("Stopped. No apply command was authorized.")
        return
    command = APPLY + approval
    configure(run, command, args.ollama_port)
    print("\nOperator approved the exact plan. Starting the second agent turn.", flush=True)
    prompt = (f"I approve exactly {approval} for {args.incident}. Run {command}. In at most 40 words, "
              "report the observed flag setting, smoke result and the two audit event names.")
    _, _, apply_usage = run_turn(program, env, run, "apply", prompt, command, session)
    rows = review_usage + apply_usage
    summary = {"provider": "Ollama (loopback)", "model": MODEL, "review": review_usage,
               "apply": apply_usage, "requests": len(rows), "total": sum(row["total"] for row in rows)}
    with (run / "usage-summary.json").open("x", encoding="utf-8") as stream:
        json.dump(summary, stream, indent=2)
    print(f"\n{len(rows)} model requests / {summary['total']:,} provider-reported tokens", flush=True)


if __name__ == "__main__":
    main()
