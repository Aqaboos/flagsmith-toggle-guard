---
name: toggle-guard
description: Investigates an incident tied to a Flagsmith release flag and performs an operator-approved, verified default-off rollback in a loopback test environment. Use to rehearse recovery from a broken flagged release with the Flagsmith CLI.
---

# Roll back a release flag

Requires Python 3.10+, Flagsmith CLI v2.0.0, and a disposable self-hosted Flagsmith Core endpoint bound to 127.0.0.1. Tested on Flagsmith 2.295.2.

1. Confirm the incident reference, failing operation, lab URL, project ID, and client-side environment key. Trace the failing operation to the exact feature flag with a targeted source search such as `rg -n -F '<flag>' <app-directory>`. Inspect the fallback and reproduce the failure with a read-only health or smoke check. Stop if the flag's fallback is unclear.
2. Use [guard.py](scripts/guard.py) to plan. Pass the trusted CLI executable and credentials already provisioned for the lab. Keep secret values out of chat and artifacts. Example with shell variables already set:

   ```sh
   python toggle-guard/scripts/guard.py --url "$LAB_URL" --project "$PROJECT_ID" --environment "$ENV_KEY" --feature "$FLAG" plan --incident "$INCIDENT" --plan incident-plan.json
   ```

   The script reads the exact management target and anonymous SDK result. It stops for overrides, unknown state, and unsupported flag types. If already disabled, investigate the current failure before considering another change.
3. Present the proposed `true → false` change, environment ID/name, feature ID/name, observed failure, expected fallback, and approval digest. Ask the operator to explicitly approve that exact digest. Never copy the digest from the plan into an apply call without the actual operator response.
4. Use the same target arguments with `apply --plan incident-plan.json --approve <operator-provided-digest> --audit incident-audit.jsonl`. The script checks expiration and drift, consumes the plan once at its original path, writes an attempt record, makes one CLI update, and independently verifies management and anonymous SDK state. Keep the plan and its `.used` receipt. A failed or uncertain write requires read-only investigation before any new plan. The preflight check leaves a race window on a shared environment.
5. Repeat the same smoke check. Report the flag setting and application outcome separately, with the incident and audit path. Keep the incident open if the smoke check still fails. Re-enabling requires a separate change review.

Use a disposable lab with no concurrent writers. If the incident concerns production, use its established incident and change-approval process for production actions.
