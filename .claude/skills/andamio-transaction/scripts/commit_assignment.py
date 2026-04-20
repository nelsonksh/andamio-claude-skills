"""
CLI: commit to an assignment on an Andamio course.

Endpoint: /v2/tx/course/student/assignment/commit
Register tx_type: assignment_submit

Terminology reminder: in Andamio, every course MODULE is an ASSIGNMENT from
the student's point of view, identified by the module's `slt_hash`. Committing
is the student pledging (and submitting evidence) that they've met the SLTs.

`assignment_info` is a ≤140-char free-text string that goes on-chain as
evidence of the work (commonly a URL or content hash).

Usage:
    python commit_assignment.py \
        --student user \
        --course-id 2ca5b9da... \
        --slt-hash 9cedc7751d25ab36ef57ce7eb63837d0814d9da4d32435d31f7f395426a0d794 \
        --assignment-info "https://example.com/my-evidence" \
        --track
"""
import argparse
import json
import sys

import commitments
import identities
from andamio_tx import Wallet, run_flow

ENDPOINT = "/v2/tx/course/student/assignment/commit"
TX_TYPE = "assignment_submit"
MAX_INFO_LEN = 140


def main():
    ap = argparse.ArgumentParser(description="Commit to a course assignment.")
    ap.add_argument("--student", required=True,
                    help="Wallet name of the committing student.")
    ap.add_argument("--course-id", required=True)
    ap.add_argument("--slt-hash", required=True,
                    help="On-chain module identifier (the assignment being committed to).")
    ap.add_argument("--assignment-info", required=True,
                    help=f"Evidence string (≤{MAX_INFO_LEN} chars). Typically a URL or hash.")
    ap.add_argument("--track", action="store_true")
    args = ap.parse_args()

    if len(args.assignment_info) > MAX_INFO_LEN:
        sys.exit(f"--assignment-info must be ≤{MAX_INFO_LEN} chars (got {len(args.assignment_info)})")

    signer = Wallet.load(args.student)
    alias = identities.get_alias(args.student)
    if not alias:
        sys.exit(f"Wallet '{args.student}' has no alias in wallets/identities.json.")

    payload = {
        "alias": alias,
        "course_id": args.course_id,
        "slt_hash": args.slt_hash,
        "assignment_info": args.assignment_info,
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

    commitments.record_commit(
        args.student, args.course_id, args.slt_hash,
        alias=alias,
        assignment_info=args.assignment_info,
        tx_hash=result["tx_hash"],
        created_at=(result.get("register") or {}).get("created_at"),
    )

    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
