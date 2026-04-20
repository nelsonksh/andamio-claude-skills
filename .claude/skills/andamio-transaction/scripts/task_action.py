"""
CLI: contributor either updates info on their active task commitment, or
leaves (releases the commitment slot).

Endpoint: /v2/tx/project/contributor/task/action
Register tx_type: task_submit

OpenAPI exposes only a single `project_info` field (≤140 chars) — no
`task_hash`, no explicit action discriminator. The endpoint description
says "update info or leave project". The gateway dispatches on the
PRESENCE of `project_info` in the request body:

  - `project_info` present (incl. empty string)  →  UPDATE-INFO path.
      Spends the contributor's active task commitment UTxO and rebuilds
      it with the new info string. The commitment STAYS — the slot is
      not released. The Andamio indexer tags the tx as a `UserBob
      REFUSED` row in the project's `assessments[]` array, but that's
      API-side bookkeeping; on-chain the commitment is still active and
      a follow-up `task/commit` for a different task will return
      422 STATE_ERROR.

  - `project_info` OMITTED entirely              →  LEAVE path.
      Releases the commitment slot. Indexer tags it as a `UserBob
      ACCEPTED` self-assessment with no new submission row. The
      contributor can immediately commit to a different task.

Confirmed on preprod (Apr 2026): a leave with empty-string `project_info`
(tx da7d671bb2be...) was followed by a commit_task that returned 422
STATE_ERROR; a leave with `project_info` OMITTED (tx 9132b6d0f59b...)
was followed by a commit_task (tx e60390a1d808...) that succeeded.

This means `--leave` and `--info ""` are NOT equivalent — the empty
string is interpreted as "update info to empty", not "leave". The CLI
enforces this: `--leave` builds the payload without the field; `--info`
includes it.

The chain targets whichever pending task commitment exists under the
signer (one active commitment per contributor per project, analogous to
a student's active assignment per course) — no `task_hash` needed.

Signer: defaults to mesh. Spending the contributor-state UTxO exercises
the stake script registered at first commit — same reasoning as
commit_task.py. See SKILL.md § Signing backends.

Usage:
    # update info
    python task_action.py --contributor user --project-id 02d703e5... \\
        --info "https://bob.example.com/eutxo-blog-post-v2-updated"

    # leave / release commitment slot
    python task_action.py --contributor user --project-id 02d703e5... --leave
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import identities
from andamio_tx import (
    Config, Logger, PROJECT_ROOT, Wallet,
    build_tx, register_tx, sign_tx, submit_tx, track_tx,
)

ENDPOINT = "/v2/tx/project/contributor/task/action"
TX_TYPE = "task_submit"
MAX_INFO_LEN = 140
MESH_DIR = Path(__file__).resolve().parent / "mesh-signer"


def _sign_with_mesh(unsigned_hex: str, wallet_name: str) -> bytes:
    skey_path = PROJECT_ROOT / "wallets" / f"{wallet_name}.payment.skey"
    proc = subprocess.run(
        ["npx", "tsx", "sign.ts",
         "--unsigned-hex", unsigned_hex,
         "--skey-file", str(skey_path), "--network", "0"],
        cwd=str(MESH_DIR),
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"mesh signer failed:\n{proc.stderr}\n{proc.stdout}")
    return bytes.fromhex(proc.stdout.strip().splitlines()[-1])


def main():
    ap = argparse.ArgumentParser(description="Update contributor info or leave project.")
    ap.add_argument("--contributor", required=True)
    ap.add_argument("--project-id", required=True)
    ap.add_argument("--info", default=None,
                    help=f"New info string (≤{MAX_INFO_LEN} chars). We believe this actually "
                         "updates the active task commitment's task_info despite the API field "
                         "being named project_info.")
    ap.add_argument("--leave", action="store_true",
                    help="Leave the project / release the active task commitment slot. "
                         "OMITS `project_info` from the payload entirely (sending empty "
                         "string is NOT the same — that's an info-update with empty value "
                         "and does NOT release the slot).")
    ap.add_argument("--signer", choices=["mesh", "pycardano"], default="mesh")
    ap.add_argument("--track", action="store_true")
    args = ap.parse_args()

    if not args.info and not args.leave:
        sys.exit("provide --info or --leave")
    if args.info and args.leave:
        sys.exit("--info and --leave are mutually exclusive")
    if args.info and len(args.info) > MAX_INFO_LEN:
        sys.exit(f"--info must be ≤{MAX_INFO_LEN} chars (got {len(args.info)})")

    signer = Wallet.load(args.contributor)
    alias = identities.get_alias(args.contributor)
    if not alias:
        sys.exit(f"Wallet '{args.contributor}' has no alias.")

    # The endpoint dispatches on the PRESENCE of `project_info`:
    #   - field present (incl. empty string) → update-info path (info_update tx).
    #     Indexer tags it as a `UserBob REFUSED` assessment + new submission row.
    #     Does NOT release the commitment slot.
    #   - field omitted entirely             → leave/exit path (release tx).
    #     Indexer tags it as a `UserBob ACCEPTED` self-assessment, no new
    #     submission row. Releases the commitment so the contributor can
    #     commit to a different task.
    # Confirmed empirically: empty-string `project_info` was followed by a
    # `commit_task` that returned 422 STATE_ERROR; omitting the field was
    # followed by a `commit_task` that succeeded.
    payload = {
        "alias": alias,
        "project_id": args.project_id,
        "initiator_data": {
            "change_address": signer.address,
            "used_addresses": [signer.address],
        },
    }
    if not args.leave:
        payload["project_info"] = args.info

    cfg = Config.load()
    log = Logger(label=f"task_action-{args.contributor}")
    log(f"log file: {log.path}")

    log(f"[1/4] BUILD  {ENDPOINT}  ({'<leave: project_info omitted>' if args.leave else f'info={args.info!r}'})")
    build_resp = build_tx(cfg, ENDPOINT, payload)
    unsigned_hex = build_resp["unsigned_tx"]
    log(f"      unsigned cbor: {len(unsigned_hex)//2} bytes")

    log(f"[2/4] SIGN   via {args.signer}")
    if args.signer == "mesh":
        signed = _sign_with_mesh(unsigned_hex, args.contributor)
    else:
        signed = sign_tx(unsigned_hex, signer)
    log(f"      signed cbor:   {len(signed)} bytes")

    log(f"[3/4] SUBMIT")
    tx_hash = submit_tx(cfg, signed)
    log(f"      tx_hash: {tx_hash}")
    log.rename(tx_hash[:12])

    log(f"[4/4] REGISTER tx_type={TX_TYPE}")
    reg = register_tx(cfg, tx_hash, TX_TYPE, instance_id=args.project_id)
    log(f"      registered: {reg.get('state')}")

    result = {
        "tx_hash": tx_hash,
        "project_id": args.project_id,
        "info_sent_as_project_info": args.info if not args.leave else None,
        "build_response": build_resp,
        "register": reg,
        "signer_backend": args.signer,
        "log_file": str(log.path),
    }
    if args.track:
        result["final_status"] = track_tx(cfg, tx_hash)
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
