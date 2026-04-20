"""
CLI: teacher assesses student assignment commitments.

Endpoint: /v2/tx/course/teacher/assignments/assess
Register tx_type: assessment_assess

The assess tx batches decisions: an array of `{alias, outcome}` pairs where
`alias` is the STUDENT's access-token alias and `outcome` is "accept" or
"refuse". The payload does NOT carry the slt_hash — the on-chain logic pairs
each decision with the student's pending commitment UTxO under this course.

Usage:
    # Single decision
    python assess_assignments.py --teacher admin --course-id <id> \\
        --decision UserBob:accept

    # Multiple decisions in one tx
    python assess_assignments.py --teacher admin --course-id <id> \\
        --decision UserBob:accept --decision CharlieDoe:refuse
"""
import argparse
import json
import sys

import commitments
import identities
from andamio_tx import Wallet, run_flow

ENDPOINT = "/v2/tx/course/teacher/assignments/assess"
TX_TYPE = "assessment_assess"


def _parse_decision(s: str) -> dict:
    if ":" not in s:
        raise argparse.ArgumentTypeError(f"expected ALIAS:OUTCOME, got {s!r}")
    alias, outcome = s.split(":", 1)
    outcome = outcome.strip().lower()
    if outcome not in ("accept", "refuse"):
        raise argparse.ArgumentTypeError(f"outcome must be accept|refuse, got {outcome!r}")
    return {"alias": alias.strip(), "outcome": outcome}


def _student_wallet_for_alias(alias: str) -> str | None:
    for wallet, rec in identities.all_identities().items():
        if rec.get("alias") == alias:
            return wallet
    return None


def main():
    ap = argparse.ArgumentParser(description="Assess student assignment commitments.")
    ap.add_argument("--teacher", required=True, help="Teacher wallet (signer).")
    ap.add_argument("--course-id", required=True)
    ap.add_argument("--decision", action="append", required=True, type=_parse_decision,
                    help="Repeat per student: ALIAS:accept or ALIAS:refuse.")
    ap.add_argument("--track", action="store_true")
    args = ap.parse_args()

    signer = Wallet.load(args.teacher)
    teacher_alias = identities.get_alias(args.teacher)
    if not teacher_alias:
        sys.exit(f"Wallet '{args.teacher}' has no alias in wallets/identities.json.")

    payload = {
        "alias": teacher_alias,
        "course_id": args.course_id,
        "initiator_data": {
            "change_address": signer.address,
            "used_addresses": [signer.address],
        },
        "assignment_decisions": args.decision,
    }

    result = run_flow(
        endpoint=ENDPOINT,
        payload=payload,
        tx_type=TX_TYPE,
        signer=signer,
        instance_id=args.course_id,
        track=args.track,
    )

    # Mirror the outcomes into local commitments store so status reflects reality.
    for dec in args.decision:
        student_wallet = _student_wallet_for_alias(dec["alias"])
        if not student_wallet:
            continue
        status = "accepted" if dec["outcome"] == "accept" else "refused"
        student_commits = commitments.all_for_student(student_wallet).get(args.course_id, {})
        for slt_hash, rec in student_commits.items():
            if rec.get("status") == "submitted":
                commitments.update_status(student_wallet, args.course_id, slt_hash,
                                          status, assessment_tx=result["tx_hash"])

    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
