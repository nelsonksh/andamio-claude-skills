"""
CLI: project manager assesses contributor task submissions.

Endpoint: /v2/tx/project/manager/tasks/assess
Register tx_type: task_assess

Project-side analog of `assess_assignments.py`. The manager submits a batch
of `{alias, outcome}` decisions where `alias` is the CONTRIBUTOR's access-
token alias and `outcome` is one of "accept" | "refuse" | "deny". The chain
pairs each decision with the contributor's pending task commitment UTxO
under this project — no `task_hash` needed.

Three outcomes (vs the two on course assessments):
  - accept : commitment accepted; reward (if any) flows to contributor on
             credential claim.
  - refuse : soft reject. On-chain task_info is wiped; commitment UTxO
             remains so contributor can re-commit with new evidence.
  - deny   : hard reject — ONLY allowed after the task's `expiration_posix`
             has passed. Pre-expiration denies are rejected by the validator.
             Use this to close out stale commitments on expired tasks.

Payload:
  - alias                : signer's (manager's) access-token alias
  - project_id           : on-chain project id
  - contributor_state_id : auto-fetched from /v2/project/user/project/{id}
  - task_decisions       : [{alias, outcome}, ...]
  - initiator_data       : signer wallet metadata

Signer: pycardano default. Assess spends the project's contributor-state
UTxO but doesn't register a new stake script (the contributors' scripts
are already registered), so vkey-only signing works.

Usage:
    # Refuse Bob's task submission
    python assess_tasks.py --manager admin --project-id 02d703e5... \\
        --decision UserBob:refuse

    # Batch: accept one, refuse another
    python assess_tasks.py --manager admin --project-id 02d703e5... \\
        --decision UserBob:accept --decision CharlieDoe:refuse
"""
import argparse
import json
import sys

import identities
import requests
from andamio_tx import Config, Wallet, _andamio_url, run_flow

ENDPOINT = "/v2/tx/project/manager/tasks/assess"
TX_TYPE = "task_assess"


def _parse_decision(s: str) -> dict:
    if ":" not in s:
        raise argparse.ArgumentTypeError(f"expected ALIAS:OUTCOME, got {s!r}")
    alias, outcome = s.split(":", 1)
    outcome = outcome.strip().lower()
    if outcome not in ("accept", "refuse", "deny"):
        raise argparse.ArgumentTypeError(
            f"outcome must be accept|refuse|deny, got {outcome!r}")
    return {"alias": alias.strip(), "outcome": outcome}


def main():
    ap = argparse.ArgumentParser(description="Assess contributor task submissions.")
    ap.add_argument("--manager", required=True, help="Manager wallet (signer).")
    ap.add_argument("--project-id", required=True)
    ap.add_argument("--contributor-state-id", default=None,
                    help="Override. If omitted, fetched from /v2/project/user/project/<id>.")
    ap.add_argument("--decision", action="append", required=True, type=_parse_decision,
                    help="Repeat per contributor: ALIAS:accept|refuse|deny.")
    ap.add_argument("--track", action="store_true")
    args = ap.parse_args()

    if not args.contributor_state_id:
        cfg = Config.load()
        r = requests.get(
            _andamio_url(cfg, f"/v2/project/user/project/{args.project_id}"),
            headers={"x-api-key": cfg.andamio_key}, timeout=15,
        )
        r.raise_for_status()
        contributor_state_id = r.json()["data"]["contributor_state_id"]
    else:
        contributor_state_id = args.contributor_state_id

    signer = Wallet.load(args.manager)
    manager_alias = identities.get_alias(args.manager)
    if not manager_alias:
        sys.exit(f"Wallet '{args.manager}' has no alias in wallets/identities.json.")

    payload = {
        "alias": manager_alias,
        "project_id": args.project_id,
        "contributor_state_id": contributor_state_id,
        "task_decisions": args.decision,
        "initiator_data": {
            "change_address": signer.address,
            "used_addresses": [signer.address],
        },
    }

    result = run_flow(
        endpoint=ENDPOINT,
        payload=payload,
        tx_type=TX_TYPE,
        signer=signer,
        instance_id=args.project_id,
        track=args.track,
    )
    result["decisions"] = args.decision
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
