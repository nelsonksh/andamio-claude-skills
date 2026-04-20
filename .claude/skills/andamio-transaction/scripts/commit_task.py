"""
CLI: contributor commits to a project task.

Endpoint: /v2/tx/project/contributor/task/commit
Register tx_type: task_submit

Project-side analog of `commit_assignment.py` (courses). The contributor
pledges evidence against a task by its `task_hash`. Self-enrolls the
contributor as a project participant on first commit (no separate
project_join needed), assuming the signer's alias has claimed every
credential listed in the project's prerequisites.

Payload:
  - alias                : signer's access-token alias (contributor auth)
  - project_id           : on-chain project id
  - contributor_state_id : auto-fetched from /v2/project/user/project/{id}
  - task_hash            : 64-hex on-chain task identifier (from tasks/list)
  - task_info            : ≤140-char free text (evidence URL / hash)
  - initiator_data       : signer wallet metadata

Signer: pycardano. Task commit doesn't register a stake script; it spends
the project's contributor-state UTxO (just like `assignment/commit` spends
the course's student-state UTxO).

Usage:
    python commit_task.py --contributor user \\
        --project-id 02d703e5... \\
        --task-hash 794227e2... \\
        --task-info "https://bob.example.com/eutxo-blog-post"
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

ENDPOINT = "/v2/tx/project/contributor/task/commit"
TX_TYPE = "task_submit"
MAX_INFO_LEN = 140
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
    ap = argparse.ArgumentParser(description="Commit to a project task.")
    ap.add_argument("--contributor", required=True)
    ap.add_argument("--project-id", required=True)
    ap.add_argument("--task-hash", required=True)
    ap.add_argument("--task-info", required=True,
                    help=f"Evidence (≤{MAX_INFO_LEN} chars). Usually a URL or content hash.")
    ap.add_argument("--contributor-state-id", default=None,
                    help="Override. If omitted, fetched from /v2/project/user/project/<id>.")
    ap.add_argument("--track", action="store_true")
    ap.add_argument("--signer", choices=["pycardano", "mesh"], default="mesh",
                    help="Default `mesh`: first-time task commit self-enrolls the contributor, "
                         "registering a stake script on their contributor-state UTxO — same "
                         "situation as project_create. Pycardano's witness isn't accepted by "
                         "the validator. See SKILL.md § Signing backends.")
    args = ap.parse_args()

    if len(args.task_info) > MAX_INFO_LEN:
        sys.exit(f"--task-info must be ≤{MAX_INFO_LEN} chars (got {len(args.task_info)})")

    if not args.contributor_state_id:
        cfg = Config.load()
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
        "task_hash": args.task_hash,
        "task_info": args.task_info,
        "initiator_data": {
            "change_address": signer.address,
            "used_addresses": [signer.address],
        },
    }

    # Inline BUILD → SIGN → SUBMIT → REGISTER (→ TRACK) so SIGN can switch backends.
    cfg = Config.load()
    log = Logger(label=f"{TX_TYPE}-{args.contributor}")
    log(f"log file: {log.path}")

    log(f"[1/5] BUILD  {ENDPOINT}")
    build_resp = build_tx(cfg, ENDPOINT, payload)
    unsigned_hex = build_resp["unsigned_tx"]
    log(f"      unsigned cbor: {len(unsigned_hex)//2} bytes")

    log(f"[2/5] SIGN   via {args.signer}")
    if args.signer == "mesh":
        signed_cbor = _sign_with_mesh(unsigned_hex, args.contributor)
    else:
        signed_cbor = sign_tx(unsigned_hex, signer)
    log(f"      signed cbor:   {len(signed_cbor)} bytes")

    log(f"[3/5] SUBMIT to Blockfrost")
    tx_hash = submit_tx(cfg, signed_cbor)
    log(f"      tx_hash: {tx_hash}")
    log.rename(tx_hash[:12])

    log(f"[4/5] REGISTER tx_type={TX_TYPE}  instance_id={args.project_id}")
    reg = register_tx(cfg, tx_hash, TX_TYPE, instance_id=args.project_id)
    log(f"      registered: {reg.get('state')}")

    result = {
        "tx_hash": tx_hash,
        "project_id": args.project_id,
        "task_hash": args.task_hash,
        "task_info": args.task_info,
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
