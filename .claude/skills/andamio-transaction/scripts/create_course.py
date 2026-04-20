"""
CLI: create an Andamio course instance on-chain.

Important: the `alias` field in the payload is the **owner's access-token alias**
(used to authenticate the signer), NOT a name for the course. The course itself
is identified by the `course_id` hash returned from the build step — there's no
human-readable course name in the API. We persist an optional `--label` locally
to make courses.json easier to scan.

Usage:
    python create_course.py --owner admin --teachers AdminAlice
    python create_course.py --owner admin --teachers AdminAlice,UserBob --label IntroToAndamio --track
"""
import argparse
import json
import sys

import identities
import instances
from andamio_tx import Wallet, run_flow

ENDPOINT = "/v2/tx/instance/owner/course/create"
TX_TYPE = "course_create"


def main():
    ap = argparse.ArgumentParser(description="Create an Andamio course instance.")
    ap.add_argument("--owner", required=True,
                    help="Wallet name of the course owner (must have an access-token alias "
                         "already recorded in wallets/identities.json).")
    ap.add_argument("--teachers", required=True,
                    help="Comma-separated list of teacher aliases (e.g. 'UserBob,AliceDoe'). "
                         "Each must already have a minted access token.")
    ap.add_argument("--label", default=None,
                    help="Optional local-only label for this course (stored in courses.json "
                         "for convenience; not sent to the API).")
    ap.add_argument("--track", action="store_true",
                    help="Poll /tx/status until terminal state (default: skip).")
    args = ap.parse_args()

    owner = Wallet.load(args.owner)
    owner_alias = identities.get_alias(args.owner)
    if not owner_alias:
        sys.exit(
            f"Wallet '{args.owner}' has no alias recorded in wallets/identities.json. "
            f"Mint an access token for it first:\n"
            f"  python mint_access_token.py --wallet {args.owner} --alias <Name>"
        )

    teachers = [t.strip() for t in args.teachers.split(",") if t.strip()]
    if not teachers:
        sys.exit("at least one teacher alias is required")

    known = {rec.get("alias") for rec in identities.all_identities().values()}
    unknown = [t for t in teachers if t not in known]
    if unknown:
        print(f"WARN: teacher aliases not found in wallets/identities.json: {unknown}",
              file=sys.stderr)
        print("     (proceeding — Andamio will reject at BUILD time if they aren't on-chain)",
              file=sys.stderr)

    payload = {
        "alias": owner_alias,
        "initiator_data": {
            "change_address": owner.address,
            "used_addresses": [owner.address],
        },
        "teachers": teachers,
    }

    result = run_flow(
        endpoint=ENDPOINT,
        payload=payload,
        tx_type=TX_TYPE,
        signer=owner,
        track=args.track,
    )

    course_id = result.get("build_response", {}).get("course_id")
    if course_id:
        instances.record_course(
            course_id,
            alias=owner_alias,
            owner_wallet=args.owner,
            teachers=teachers,
            tx_hash=result["tx_hash"],
            created_at=(result.get("register") or {}).get("created_at"),
            extra={"label": args.label} if args.label else None,
        )
        result["course_id"] = course_id

    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
