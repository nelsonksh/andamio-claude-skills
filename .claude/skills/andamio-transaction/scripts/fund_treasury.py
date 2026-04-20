"""
CLI: add funds to a project's treasury.

Endpoint: /v2/tx/project/user/treasury/add-funds
Register tx_type: treasury_fund

Anyone with an alias can fund a project — the signer doesn't need to be the
owner or a manager. The deposited value lands in the project's treasury UTxO
and becomes spendable by future project flows (task rewards, etc.).

Payload:
  - alias          : signer's access-token alias (auth)
  - project_id     : the on-chain project id
  - deposit_value  : [[asset_class, qty], ...]  — "lovelace" for ADA, otherwise
                     "<policy_id>.<asset_name_hex>" for native tokens
  - initiator_data : signer wallet metadata (change/used addresses)

Signer default is pycardano. This tx doesn't register a stake script so the
mesh fallback isn't needed; pass --signer mesh only if submit fails with the
characteristic bare `error` (see SKILL.md § Signing backends).

Usage:
    python fund_treasury.py --funder admin --project-id 02d703e5... --ada 200
"""
import argparse
import json
import sys

import identities
from andamio_tx import Wallet, run_flow

ENDPOINT = "/v2/tx/project/user/treasury/add-funds"
TX_TYPE = "treasury_fund"


def main():
    ap = argparse.ArgumentParser(description="Add funds to a project treasury.")
    ap.add_argument("--funder", required=True, help="Wallet name to sign + pay from.")
    ap.add_argument("--project-id", required=True)
    ap.add_argument("--ada", type=float, default=None,
                    help="ADA amount (converted to lovelace). Mutually exclusive with --asset.")
    ap.add_argument("--asset", action="append", default=[],
                    help="Repeatable. Format: <asset_class>:<qty>  e.g. "
                         "'lovelace:200000000' or '<policy>.<name_hex>:1'.")
    ap.add_argument("--track", action="store_true")
    args = ap.parse_args()

    deposit_value: list[list] = []
    if args.ada is not None:
        deposit_value.append(["lovelace", int(round(args.ada * 1_000_000))])
    for spec in args.asset:
        cls, qty = spec.rsplit(":", 1)
        deposit_value.append([cls, int(qty)])
    if not deposit_value:
        sys.exit("provide --ada or at least one --asset")

    funder = Wallet.load(args.funder)
    funder_alias = identities.get_alias(args.funder)
    if not funder_alias:
        sys.exit(f"Wallet '{args.funder}' has no alias in wallets/identities.json.")

    payload = {
        "alias": funder_alias,
        "project_id": args.project_id,
        "deposit_value": deposit_value,
        "initiator_data": {
            "change_address": funder.address,
            "used_addresses": [funder.address],
        },
    }

    result = run_flow(
        endpoint=ENDPOINT,
        payload=payload,
        tx_type=TX_TYPE,
        signer=funder,
        instance_id=args.project_id,
        track=args.track,
    )
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
