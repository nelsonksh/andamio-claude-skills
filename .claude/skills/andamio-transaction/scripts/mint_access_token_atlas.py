"""
Mint an Andamio access token directly via Atlas (no gateway).

Usage:
    python mint_access_token_atlas.py --wallet admin --alias AdminAlice
    python mint_access_token_atlas.py --wallet user  --alias UserBob
"""
import argparse
import json
from andamio_tx_atlas import Wallet, run_flow

ENDPOINT = "/v2/tx/global/user/access-token/mint"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wallet", required=True, help="Wallet name under ./wallets/")
    ap.add_argument("--alias", required=True, help="Alias (1-31 chars)")
    args = ap.parse_args()

    if not (1 <= len(args.alias) <= 31):
        raise SystemExit(f"alias must be 1-31 chars, got {len(args.alias)}")

    wallet = Wallet.load(args.wallet)
    payload = {"alias": args.alias, "initiator_data": wallet.address}

    result = run_flow(endpoint=ENDPOINT, payload=payload, signer=wallet)
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
