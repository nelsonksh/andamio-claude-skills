"""
CLI: project manager adds or removes tasks on a project.

Endpoint: /v2/tx/project/manager/tasks/manage
Register tx_type: tasks_manage

Project tasks are the project-side analog of course modules — a manager
publishes a task, contributors commit to it, managers assess. Like modules,
they live on the project's state UTxO and this tx is the only way to
add/remove them.

Payload:
  - alias                : signer's access-token alias (manager auth)
  - project_id           : on-chain project id
  - contributor_state_id : fetched from /v2/project/user/project/{project_id}
                           (analog of student_state_id on courses). Required
                           on every manage tx so the chain knows which
                           contributor-state validator to honor.
  - tasks_to_add         : [TaskData]   (or [])
  - tasks_to_remove      : [TaskData]   (or [])  — must exactly match the
                                                   on-chain TaskData to remove
  - deposit_value        : [[asset_class, qty], ...]  — total locked across
                           all added tasks. Leave empty for zero-reward tasks.
  - initiator_data       : signer wallet metadata

TaskData fields:
  - project_content    : human-readable description
  - expiration_posix   : unix timestamp in MILLISECONDS (not seconds!)
  - lovelace_amount    : per-task ADA reward in lovelace (0 = no reward)
  - native_assets      : [[asset_class, qty], ...]  (empty for no tokens)

Signer: pycardano by default (this tx doesn't register a stake script;
only `project_create` has needed the mesh fallback so far — see SKILL.md
§ Signing backends).

Usage:
    # Two tasks, no reward, expiring in 30 days
    python manage_tasks.py --manager admin \\
        --project-id 02d703e5... \\
        --add "Task A description" --add "Task B description" \\
        --expires-days 30
"""
import argparse
import json
import sys
import time

import identities
from andamio_tx import Wallet, run_flow

ENDPOINT = "/v2/tx/project/manager/tasks/manage"
TX_TYPE = "tasks_manage"


def main():
    ap = argparse.ArgumentParser(description="Add/remove project tasks.")
    ap.add_argument("--manager", required=True)
    ap.add_argument("--project-id", required=True)
    ap.add_argument("--contributor-state-id", default=None,
                    help="Override. If omitted, fetched from /v2/project/user/project/<id>.")
    ap.add_argument("--add", action="append", default=[],
                    help="Repeatable. project_content string for a new task.")
    ap.add_argument("--expires-days", type=int, default=30,
                    help="Days until expiration for every --add task (default: 30).")
    ap.add_argument("--expires-minutes", type=int, default=None,
                    help="Override --expires-days with a minute-granularity window. "
                         "Useful for testing the `deny` assess outcome, which is only "
                         "allowed after the task's expiration_posix has passed.")
    ap.add_argument("--lovelace-per-task", type=int, default=0,
                    help="Per-task reward in lovelace (default: 0).")
    ap.add_argument("--remove-file", default=None,
                    help="JSON file with a list of full TaskData objects to remove.")
    ap.add_argument("--deposit-lovelace", type=int, default=0,
                    help="Total deposit_value lovelace across all added tasks (default: 0).")
    ap.add_argument("--track", action="store_true")
    args = ap.parse_args()

    # Resolve contributor_state_id from the public project endpoint if not given.
    if not args.contributor_state_id:
        import requests
        from andamio_tx import Config, _andamio_url
        cfg = Config.load()
        r = requests.get(
            _andamio_url(cfg, f"/v2/project/user/project/{args.project_id}"),
            headers={"x-api-key": cfg.andamio_key}, timeout=15,
        )
        r.raise_for_status()
        contributor_state_id = r.json()["data"]["contributor_state_id"]
    else:
        contributor_state_id = args.contributor_state_id

    # Build tasks_to_add from --add strings.
    # expiration_posix is MILLISECONDS — the schema example (1776421758000) is
    # ~13 digits, confirming ms not seconds.
    if args.expires_minutes is not None:
        expiration_ms = int((time.time() + args.expires_minutes * 60) * 1000)
    else:
        expiration_ms = int((time.time() + args.expires_days * 86400) * 1000)
    tasks_to_add = [
        {
            "project_content": content,
            "expiration_posix": expiration_ms,
            "lovelace_amount": args.lovelace_per_task,
            "native_assets": [],
        }
        for content in args.add
    ]

    tasks_to_remove = []
    if args.remove_file:
        tasks_to_remove = json.loads(open(args.remove_file).read())

    if not tasks_to_add and not tasks_to_remove:
        sys.exit("provide at least one --add or --remove-file")

    signer = Wallet.load(args.manager)
    alias = identities.get_alias(args.manager)
    if not alias:
        sys.exit(f"Wallet '{args.manager}' has no alias.")

    deposit_value = [["lovelace", args.deposit_lovelace]] if args.deposit_lovelace > 0 else []

    payload = {
        "alias": alias,
        "project_id": args.project_id,
        "contributor_state_id": contributor_state_id,
        "tasks_to_add": tasks_to_add,
        "tasks_to_remove": tasks_to_remove,
        "deposit_value": deposit_value,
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
    # Echo the tasks we added — their task_hashes will appear in the build
    # response if the API returns them, useful for later remove/assess.
    result["tasks_added"] = tasks_to_add
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
