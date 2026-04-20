"""
CLI: student claims course credentials and exits the course.

Endpoint: /v2/tx/course/student/credential/claim
Register tx_type: credential_claim

This is assignment-lifecycle scenario 4: the student leaves their active
commitment AND mints credential tokens for every accepted SLT in one tx.
After this, the student's course state UTxO is consumed; they can re-enroll
by committing to any assignment again later (which self-enrolls).

The payload carries no slt_hash list — the chain mints credentials for every
module the student has in `accepted` status.

Usage:
    python claim_credentials.py --student user --course-id 2ca5b9da...
"""
import argparse
import json
import sys

import commitments
import identities
from andamio_tx import Wallet, run_flow

ENDPOINT = "/v2/tx/course/student/credential/claim"
TX_TYPE = "credential_claim"


def main():
    ap = argparse.ArgumentParser(description="Claim course credentials (exits the course).")
    ap.add_argument("--student", required=True)
    ap.add_argument("--course-id", required=True)
    ap.add_argument("--track", action="store_true")
    args = ap.parse_args()

    signer = Wallet.load(args.student)
    alias = identities.get_alias(args.student)
    if not alias:
        sys.exit(f"Wallet '{args.student}' has no alias in wallets/identities.json.")

    payload = {
        "alias": alias,
        "course_id": args.course_id,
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
        instance_id=args.course_id,
        track=args.track,
    )

    # Mirror claim into local state in a single load/save cycle:
    #   submitted → left (commitment released without assessment)
    #   accepted  → claimed (credential minted)
    # Doing this inline (not via update_status) avoids load/save races.
    data = commitments._load()
    for slt_hash, rec in data.get(args.student, {}).get(args.course_id, {}).items():
        if rec.get("status") == "submitted":
            rec["status"] = "left"
            rec["left_by_tx"] = result["tx_hash"]
        elif rec.get("status") == "accepted":
            rec["status"] = "claimed"
            rec["claim_tx"] = result["tx_hash"]
    commitments._save(data)

    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
