"""
CLI: manage (add/remove/update) course modules on an Andamio course.

Endpoint: /v2/tx/course/teacher/modules/manage
Register tx_type: modules_manage

Payload file is a JSON object with any of these keys (all optional arrays):
    modules_to_add:    [ { slts, prereq_slt_hashes, allowed_student_state_ids }, ... ]
    modules_to_remove: [ slt_hash, ... ]
    modules_to_update: [ { slt_hash, prereq_slt_hashes, allowed_student_state_ids }, ... ]

Note on `allowed_student_state_ids`: on update you MUST repeat the existing
student_state_id(s) — the API replaces rather than merges, so omitting them
would wipe the list. Get the course's student_state_id from
    GET /v2/course/user/course/get/{course_id}

Usage:
    python manage_modules.py \
        --owner admin \
        --course-id 2ca5b9da... \
        --payload-file /tmp/add_modules.json \
        --track
"""
import argparse
import json
import sys
from pathlib import Path

import identities
from andamio_tx import Wallet, run_flow

ENDPOINT = "/v2/tx/course/teacher/modules/manage"
TX_TYPE = "modules_manage"


def main():
    ap = argparse.ArgumentParser(description="Manage course modules (add/remove/update).")
    ap.add_argument("--owner", required=True,
                    help="Wallet name of the signer (must be a teacher; owner's alias is used).")
    ap.add_argument("--course-id", required=True)
    ap.add_argument("--payload-file", required=True,
                    help="JSON file with modules_to_add / modules_to_remove / modules_to_update.")
    ap.add_argument("--track", action="store_true")
    args = ap.parse_args()

    signer = Wallet.load(args.owner)
    alias = identities.get_alias(args.owner)
    if not alias:
        sys.exit(f"Wallet '{args.owner}' has no alias in wallets/identities.json.")

    ops = json.loads(Path(args.payload_file).read_text())
    if not any(ops.get(k) for k in ("modules_to_add", "modules_to_remove", "modules_to_update")):
        sys.exit("payload must contain at least one of modules_to_add/remove/update")

    payload = {
        "alias": alias,
        "course_id": args.course_id,
        "initiator_data": {
            "change_address": signer.address,
            "used_addresses": [signer.address],
        },
        "modules_to_add": ops.get("modules_to_add", []),
        "modules_to_remove": ops.get("modules_to_remove", []),
        "modules_to_update": ops.get("modules_to_update", []),
    }

    result = run_flow(
        endpoint=ENDPOINT,
        payload=payload,
        tx_type=TX_TYPE,
        signer=signer,
        instance_id=args.course_id,
        track=args.track,
    )

    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
