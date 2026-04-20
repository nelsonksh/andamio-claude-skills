"""
CLI: create an Andamio project instance on-chain.

Endpoint: /v2/tx/instance/owner/project/create
Register tx_type: project_create

Payload notes:
- `alias` is the OWNER's access-token alias (signer auth), not a project name.
- `managers` is a list of access-token aliases (analogous to course teachers).
- `course_prereqs` is `[[course_id, [slt_hash, ...]], ...]` — groups of SLTs
  per course that a contributor must have claimed before joining. Empty list
  means no prereqs. The OpenAPI spec declares this as `array of array of any`
  (generic) so the exact shape isn't documented; this grouping matches how
  courses/modules relate on-chain.
- No human-readable project name in the API; use `--label` for a local-only
  mnemonic stored in projects.json.

Usage:
    python create_project.py --owner admin --managers AdminAlice \\
        --prereq-course 2ca5b9da... --prereq-slt 9cedc775... \\
        --label FirstProject
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import identities
import instances
from andamio_tx import (
    Config, Logger, PROJECT_ROOT, Wallet,
    build_tx, register_tx, submit_tx, track_tx,
)

ENDPOINT = "/v2/tx/instance/owner/project/create"
TX_TYPE = "project_create"
MESH_DIR = Path(__file__).resolve().parent / "mesh-signer"


def _sign_with_mesh(unsigned_hex: str, wallet_name: str, network_id: int = 0) -> bytes:
    """Shell out to scripts/mesh-signer. See `mesh-signer/sign.ts` for why this
    exists — pycardano's witness set isn't accepted by the project validator."""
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
        raise RuntimeError(f"mesh signer failed:\nstderr:\n{proc.stderr}\nstdout:\n{proc.stdout}")
    return bytes.fromhex(proc.stdout.strip().splitlines()[-1])


def main():
    ap = argparse.ArgumentParser(description="Create an Andamio project instance.")
    ap.add_argument("--owner", required=True)
    ap.add_argument("--managers", required=True,
                    help="Comma-separated list of manager aliases.")
    ap.add_argument("--prereq-course", action="append", default=[],
                    help="course_id for a prereq group. Pair with --prereq-slt (repeatable).")
    ap.add_argument("--prereq-slt", action="append", default=[],
                    help="Comma-separated slt_hashes for the matching --prereq-course slot.")
    ap.add_argument("--deposit-lovelace", type=int, default=50_000_000,
                    help="Project deposit locked with the minting tx (default: 50 ADA).")
    ap.add_argument("--label", default=None, help="Local-only mnemonic for projects.json.")
    ap.add_argument("--track", action="store_true")
    ap.add_argument("--signer", choices=["mesh", "pycardano"], default="mesh",
                    help="Signing backend. Defaults to `mesh` because project_create registers a "
                         "stake script whose certificate is witnessed by a native (multisig) script. "
                         "The node wants signatures emitted in the witness layout that CIP-30 signing "
                         "produces; pycardano's bare VerificationKeyWitness is rejected at submit. "
                         "See SKILL.md § Signing backends.")
    args = ap.parse_args()

    if len(args.prereq_course) != len(args.prereq_slt):
        sys.exit("--prereq-course and --prereq-slt must be paired positionally (same count).")

    # course_prereqs: `[[course_id, [slt_hash, ...]], ...]` — grouped per course.
    # Schema declares `array of array of any`. Go rejects objects; API parser
    # confirmed position [1] must be an Array (the slt_hash list).
    course_prereqs = [
        [course_id, [s.strip() for s in slts.split(",") if s.strip()]]
        for course_id, slts in zip(args.prereq_course, args.prereq_slt)
    ]

    owner = Wallet.load(args.owner)
    owner_alias = identities.get_alias(args.owner)
    if not owner_alias:
        sys.exit(f"Wallet '{args.owner}' has no alias in wallets/identities.json.")

    managers = [m.strip() for m in args.managers.split(",") if m.strip()]
    if not managers:
        sys.exit("at least one manager alias is required")

    payload = {
        "alias": owner_alias,
        "managers": managers,
        "course_prereqs": course_prereqs,
    }

    # We inline the flow here (instead of run_flow) so SIGN can pick between
    # backends. Everything else matches andamio_tx.run_flow step-for-step.
    cfg = Config.load()
    log = Logger(label=f"{TX_TYPE}-{args.owner}")
    log(f"log file: {log.path}")

    log(f"[1/5] BUILD  {ENDPOINT}")
    build_resp = build_tx(cfg, ENDPOINT, payload)
    unsigned_hex = build_resp["unsigned_tx"]
    project_id = build_resp.get("project_id")
    log(f"      unsigned cbor: {len(unsigned_hex)//2} bytes  project_id={project_id}")

    log(f"[2/5] SIGN   via {args.signer}")
    if args.signer == "mesh":
        signed_cbor = _sign_with_mesh(unsigned_hex, args.owner)
    else:
        from andamio_tx import sign_tx
        signed_cbor = sign_tx(unsigned_hex, owner)
    log(f"      signed cbor:   {len(signed_cbor)} bytes")

    log(f"[3/5] SUBMIT to Blockfrost")
    tx_hash = submit_tx(cfg, signed_cbor)
    log(f"      tx_hash: {tx_hash}")
    log.rename(tx_hash[:12])

    log(f"[4/5] REGISTER tx_type={TX_TYPE}  instance_id={project_id}")
    reg = register_tx(cfg, tx_hash, TX_TYPE, instance_id=project_id)
    log(f"      registered: {reg.get('state') or reg.get('status')}")

    result = {
        "tx_hash": tx_hash,
        "project_id": project_id,
        "build_response": build_resp,
        "instance_id": project_id,
        "register": reg,
        "signer_backend": args.signer,
        "log_file": str(log.path),
    }

    if args.track:
        log(f"[5/5] TRACK")
        result["final_status"] = track_tx(
            cfg, tx_hash,
            on_poll=lambda n, s: log(f"      poll #{n}  state={(s or {}).get('state')}"),
        )

    if project_id:
        instances.record_project(
            project_id,
            alias=owner_alias,
            owner_wallet=args.owner,
            managers=managers,
            course_prereqs=course_prereqs,
            tx_hash=tx_hash,
            created_at=(reg or {}).get("created_at"),
            extra={
                **({"label": args.label} if args.label else {}),
                "signer_backend": args.signer,
            } or None,
        )

    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
