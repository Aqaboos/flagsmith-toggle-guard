# Toggle Guard

Toggle Guard rehearses a feature-flag rollback for an incident. In the demo, a synthetic expedited checkout fails. The skill traces the checkout path to `expedited_checkout`, plans a single change, waits for operator approval, and disables the default in the exact environment. It then verifies what Flagsmith stores, what the SDK resolves, and whether the checkout recovers.

## Run the lab

Requirements are Docker Compose, Python 3.10 or newer, and the [Flagsmith CLI v2.0.0](https://github.com/Flagsmith/flagsmith-cli/releases/tag/v2.0.0) on your path. The Compose file pins Flagsmith 2.295.2 and PostgreSQL by digest.

From the repository root, start the lab in one terminal.

```sh
docker compose -f demo/compose.yaml up
```

Use `wsl -d Ubuntu -- docker compose -f demo/compose.yaml up` if Docker runs inside WSL Ubuntu. Once `http://127.0.0.1:18984/health/liveness/` returns HTTP 200, open a second terminal and seed a fresh lab fixture.

```sh
python demo/provision.py --output .local/lab.json
```

Pass `--wsl` when using WSL Ubuntu from Windows. Provisioning creates an isolated example project, two environments, four flags, and a disposable lab API key directly in the self-hosted server. Use a fresh filename for a fresh fixture. Keep `.local/` private.

Verify the entire scenario and its safety checks.

```sh
python tests/live.py --cli /path/to/flagsmith --lab .local/lab.json
```

This command exercises the real CLI against the live Docker instance and simulates operator approval for the test. Use a separate fresh fixture before following the manual walkthrough.

The [Live Flagsmith lab workflow](.github/workflows/lab.yml) reruns this scenario on every push and pull request. It verifies six safety checks against a disposable server using a checksum-verified Flagsmith CLI, then removes the lab and its credentials.

## Rehearse with an agent

From the repository root, provision a lab at `.local/incident/lab.json` using the command above with that output path. Load `toggle-guard/SKILL.md` in your coding agent and ask it to investigate the synthetic checkout timeout. The following wrapper keeps all fixture credentials on the local machine and returns the checkout source trace, observed failure, and exact Flagsmith plan.

```sh
python demo/rehearse.py review --incident INC-DEMO-07
```

Review the project, environment, feature, proposed direction and approval digest. The agent must stop here for an explicit operator decision. After the operator supplies the approved digest, the agent can run:

```sh
python demo/rehearse.py apply --approve <operator-supplied-digest>
```

The wrapper calls the same guard used in the manual walkthrough, reruns checkout, and prints the audit event names. Use `--cli /path/to/flagsmith` and `--run-dir /path/to/fixture-directory` before the subcommand for a different CLI or fixture. Use a fresh fixture directory for each rehearsal.

### Run the local coding-agent demo

The optional reference runner requires OpenCode 1.19.5 on your path and Ollama serving `gemma4:e4b` on its default loopback port. It gives OpenCode the full skill and access to the review command, then waits for the operator. Only after you paste the reviewed digest does the second turn receive permission to run that exact apply command. Press Enter at the approval prompt to end the rehearsal.

```sh
python demo/provision.py --output .local/agent/lab.json
python demo/agent.py --run-dir .local/agent --cli /path/to/flagsmith
```

Add `--wsl` to provisioning on Windows when Docker is in WSL Ubuntu. Keep the fixture directory private. It contains the raw agent events, plan, audit and per-step token counters in `usage-summary.json`. The runner counts both turns. Model generation, tool execution and operator reading time vary by machine and incident.

## Walk through an incident

Load [the Agent Skill](toggle-guard/SKILL.md) in your coding agent, or use the commands below manually. The failing path is in [the demo checkout](demo/checkout.py). Search for `expedited_checkout` to find the flag and read the status of both checkout paths. The checkout uses Flagsmith's anonymous SDK API and simulates a gateway timeout while the expedited path is enabled.

PowerShell, from the repository root with `flagsmith` on your path:

```powershell
python demo/provision.py --output .local/incident.json
$lab = Get-Content -Raw .local/incident.json | ConvertFrom-Json
$env:FLAGSMITH_API_KEY_127_0_0_1_18984 = $lab.lab_key
$target = @('--url', 'http://127.0.0.1:18984', '--project', $lab.project,
            '--environment', $lab.environment, '--feature', 'expedited_checkout')
python demo/checkout.py --environment $lab.environment
python toggle-guard/scripts/guard.py @target plan --incident INC-DEMO-07 --plan .local/plan.json
```

Expected checkout before the change is `failed`, using the expedited path. Review the plan's environment, feature, and direction. The operator must provide the digest from their reviewed plan. A digest binds the plan's contents. The operator owns the authorization decision.

```powershell
$approval = Read-Host 'Enter the digest of the plan you approve'
python toggle-guard/scripts/guard.py @target apply --plan .local/plan.json --approve $approval --audit .local/audit.jsonl
python demo/checkout.py --environment $lab.environment
Get-Content .local/audit.jsonl
```

Expected checkout after the change is `passed`, using the standard path. The audit records the planned snapshot before the write and the verified setting afterward. The skill keeps the incident open if the smoke test still fails.

## What the guard checks

The script uses `project get`, `environment get`, `feature get`, `flag get`, and `evaluate` with narrow `--jq` projections. It binds the immutable feature ID, re-reads the snapshot immediately before the one `flag update --disable`, and verifies management and anonymous SDK state afterward.

The workflow supports standard flags in an isolated loopback Core environment with no overrides. It refuses expired or consumed plans, altered approvals, target mismatches, configuration drift, and flags with overrides. Keep each plan and its `.used` receipt together. The preflight and write are separate CLI operations, so run the lab with no concurrent writers. The guard's second read cannot enforce an atomic compare-and-set.

See the [Flagsmith CLI docs](https://docs.flagsmith.com/integrating-with-flagsmith/CLI), [Docker setup guide](https://docs.flagsmith.com/deployment-self-hosting/hosting-guides/docker), and [Agent Skills specification](https://agentskills.io/specification).
