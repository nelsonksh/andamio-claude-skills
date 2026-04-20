"""
CLI: contributor claims project credentials and exits the project.

Endpoint: /v2/tx/project/contributor/credential/claim
Register tx_type: project_credential_claim

Project-side analog of `claim_credentials.py` (courses), but with one
important divergence: the project endpoint REQUIRES the contributor to
have NO active commitment when claiming. If you call this while Bob has
a pending task commitment, BUILD returns 422 STATE_ERROR with
"Contributor is committed." — the project chain does NOT bundle "leave
active commitment + mint accepted credentials" into a single tx the way
the course `credential/claim` does.

Workflow on the project side is therefore TWO txs:
  1. `task_action.py --leave`                  (release commitment slot)
  2. `claim_project_credentials.py`            (mint accepted credentials)

Confirmed empirically (Apr 2026): claim with active L2 commitment →
422 STATE_ERROR "Contributor is committed."; claim after a successful
--leave → tx 0af51350d39f... succeeded and minted credential tokens for
both accepted tasks (794227e2 and a47fc0d9).

The payload carries no task_hash list — the chain mints credentials for
every task the contributor has in `accepted` status.

Note: the gateway looks up the project's commission rate from the DB API
(cached 5 min in Redis) and injects it as fee_rate — clients cannot
supply or override it. A 503 from this endpoint means the DB API was
unreachable; retry shortly.

Signer: defaults to mesh — claim spends the contributor-state UTxO whose
stake script was registered at first commit (same reasoning as
commit_task.py and task_action.py).

Usage:
    python claim_project_credentials.py --contributor user --project-id 02d703e5...
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import identities
import requests
from andamio_tx import (
    Config, Logger, PROJECT_ROOT, Wallet, _andamio_url,
    build_tx, register_tx, sign_tx, submit_tx, track_tx,
)

ENDPOINT = "/v2/tx/project/contributor/credential/claim"
TX_TYPE = "project_credential_claim"
MESH_DIR = Path(__file__).resolve().parent / "mesh-signer"


def _sign_with_mesh(unsigned_hex: str, wallet_name: str, network_id: int = 0) -> bytes:
    skey_path = PROJECT_ROOT / "wallets" / f"{wallet_name}.payment.skey"
    proc = subprocess.run(
        ["npx", "tsx", "sign.ts",
         "--unsigned-hex", unsigned_hex,
         "--skey-file", str(skey_path),
         "--network", str(network_id)],
        cwd=str(MESH_DIR),
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"mesh signer failed:\n{proc.stderr}\n{proc.stdout}")
    return bytes.fromhex(proc.stdout.strip().splitlines()[-1])


def main():
    ap = argparse.ArgumentParser(description="Claim project credentials and exit the project.")
    ap.add_argument("--contributor", required=True)
    ap.add_argument("--project-id", required=True)
    ap.add_argument("--contributor-state-id", default=None,
                    help="Override. If omitted, fetched from /v2/project/user/project/<id>.")
    ap.add_argument("--signer", choices=["mesh", "pycardano"], default="mesh")
    ap.add_argument("--track", action="store_true")
    args = ap.parse_args()

    cfg = Config.load()
    if not args.contributor_state_id:
        r = requests.get(
            _andamio_url(cfg, f"/v2/project/user/project/{args.project_id}"),
            headers={"x-api-key": cfg.andamio_key}, timeout=15,
        )
        r.raise_for_status()
        contributor_state_id = r.json()["data"]["contributor_state_id"]
    else:
        contributor_state_id = args.contributor_state_id

    signer = Wallet.load(args.contributor)
    alias = identities.get_alias(args.contributor)
    if not alias:
        sys.exit(f"Wallet '{args.contributor}' has no alias.")

    payload = {
        "alias": alias,
        "project_id": args.project_id,
        "contributor_state_id": contributor_state_id,
        "initiator_data": {
            "change_address": signer.address,
            "used_addresses": [signer.address],
        },
    }

    log = Logger(label=f"{TX_TYPE}-{args.contributor}")
    log(f"log file: {log.path}")

    log(f"[1/5] BUILD  {ENDPOINT}")
    build_resp = build_tx(cfg, ENDPOINT, payload)
    unsigned_hex = build_resp["unsigned_tx"]
    log(f"      unsigned cbor: {len(unsigned_hex)//2} bytes")

    log(f"[2/5] SIGN   via {args.signer}")
    if args.signer == "mesh":
        signed = _sign_with_mesh(unsigned_hex, args.contributor)
    else:
        signed = sign_tx(unsigned_hex, signer)
    log(f"      signed cbor:   {len(signed)} bytes")

    log(f"[3/5] SUBMIT")
    tx_hash = submit_tx(cfg, signed)
    log(f"      tx_hash: {tx_hash}")
    log.rename(tx_hash[:12])

    log(f"[4/5] REGISTER tx_type={TX_TYPE}")
    reg = register_tx(cfg, tx_hash, TX_TYPE, instance_id=args.project_id)
    log(f"      registered: {reg.get('state')}")

    result = {
        "tx_hash": tx_hash,
        "project_id": args.project_id,
        "build_response": build_resp,
        "register": reg,
        "signer_backend": args.signer,
        "log_file": str(log.path),
    }
    if args.track:
        log("[5/5] TRACK")
        result["final_status"] = track_tx(
            cfg, tx_hash,
            on_poll=lambda n, s: log(f"      poll #{n}  state={(s or {}).get('state')}"),
        )
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
