"""
CLI: mint an Andamio access token for one or more wallets.

Usage:
    python mint_access_token.py --wallet admin --alias AdminAlice
    python mint_access_token.py --wallet admin --alias AdminAlice --no-track
    python mint_access_token.py --wallet user  --alias UserBob
"""
import argparse
import json
import sys

import identities
from andamio_tx import Wallet, run_flow

ENDPOINT = "/v2/tx/global/user/access-token/mint"
TX_TYPE = "access_token_mint"


def main():
    ap = argparse.ArgumentParser(description="Mint an Andamio access token for a wallet.")
    ap.add_argument("--wallet", required=True,
                    help="Wallet name under ./wallets/ (e.g. 'admin', 'user').")
    ap.add_argument("--alias", required=True,
                    help="Plain-text alias (1-31 chars) stored as the token name.")
    ap.add_argument("--track", action="store_true",
                    help="After register, poll /tx/status until the state is updated/failed/expired "
                         "(can take minutes on preprod while Andamioscan indexes). Default: skip.")
    args = ap.parse_args()

    if not (1 <= len(args.alias) <= 31):
        sys.exit(f"alias must be 1-31 chars, got {len(args.alias)}")

    wallet = Wallet.load(args.wallet)

    existing_alias = identities.get_alias(args.wallet)
    if existing_alias and existing_alias != args.alias:
        sys.exit(
            f"Wallet '{args.wallet}' already has alias '{existing_alias}' recorded. "
            f"Refusing to overwrite with '{args.alias}'. "
            f"Edit wallets/identities.json manually if this is intentional."
        )

    payload = {"alias": args.alias, "initiator_data": wallet.address}

    result = run_flow(
        endpoint=ENDPOINT,
        payload=payload,
        tx_type=TX_TYPE,
        signer=wallet,
        track=args.track,
    )

    minted_at = (result.get("register") or {}).get("created_at")
    identities.record_access_token_mint(
        wallet=args.wallet,
        alias=args.alias,
        address=wallet.address,
        tx_hash=result["tx_hash"],
        minted_at=minted_at,
    )

    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
