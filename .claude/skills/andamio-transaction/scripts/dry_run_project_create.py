"""
BUILD + SIGN only (no SUBMIT, no REGISTER). Dumps signed CBOR hex to a file
so you can inspect / submit manually. Useful when we want to hand the exact
bytes to someone else or diff against a known-good tx.

Usage:
    python dry_run_project_create.py --owner admin --managers AdminAlice \\
        --prereq-course <course_id> --prereq-slt <slt_hash>[,<slt_hash>] \\
        [--out logs/project-create-signed.cbor.hex]
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import identities
from andamio_tx import Config, Wallet, build_tx, sign_tx, PROJECT_ROOT

ENDPOINT = "/v2/tx/instance/owner/project/create"
MESH_DIR = Path(__file__).resolve().parent / "mesh-signer"


def sign_with_mesh(unsigned_hex: str, wallet_name: str, network_id: int = 0) -> bytes:
    """Shell out to the MeshJS signer. Use this when pycardano's witness isn't
    accepted by the validator (native-script / multisig contexts)."""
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
    signed_hex = proc.stdout.strip().splitlines()[-1]
    return bytes.fromhex(signed_hex)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--owner", required=True)
    ap.add_argument("--managers", required=True)
    ap.add_argument("--prereq-course", action="append", default=[])
    ap.add_argument("--prereq-slt", action="append", default=[])
    ap.add_argument("--out", default=None,
                    help="Path to write signed CBOR hex (default: logs/project-create-signed.cbor.hex)")
    ap.add_argument("--signer", choices=["pycardano", "mesh"], default="pycardano",
                    help="Which signer to use. 'mesh' shells out to scripts/mesh-signer.")
    args = ap.parse_args()

    if len(args.prereq_course) != len(args.prereq_slt):
        sys.exit("--prereq-course and --prereq-slt must be paired positionally.")

    course_prereqs = [
        [cid, [s.strip() for s in slts.split(",") if s.strip()]]
        for cid, slts in zip(args.prereq_course, args.prereq_slt)
    ]

    owner = Wallet.load(args.owner)
    owner_alias = identities.get_alias(args.owner)
    if not owner_alias:
        sys.exit(f"Wallet '{args.owner}' has no alias.")

    managers = [m.strip() for m in args.managers.split(",") if m.strip()]

    payload = {
        "alias": owner_alias,
        "managers": managers,
        "course_prereqs": course_prereqs,
    }

    cfg = Config.load()
    print(f"BUILD {ENDPOINT}", file=sys.stderr)
    build_resp = build_tx(cfg, ENDPOINT, payload)
    unsigned_hex = build_resp["unsigned_tx"]
    project_id = build_resp.get("project_id")
    print(f"  unsigned: {len(unsigned_hex)//2} bytes  project_id={project_id}", file=sys.stderr)

    print(f"SIGN with '{args.owner}' via {args.signer}", file=sys.stderr)
    if args.signer == "mesh":
        signed_bytes = sign_with_mesh(unsigned_hex, args.owner)
    else:
        signed_bytes = sign_tx(unsigned_hex, owner)
    signed_hex = signed_bytes.hex()
    print(f"  signed:   {len(signed_bytes)} bytes", file=sys.stderr)

    out_path = Path(args.out) if args.out else (PROJECT_ROOT / "logs" / "project-create-signed.cbor.hex")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(signed_hex + "\n")
    print(f"wrote {out_path}", file=sys.stderr)

    print(json.dumps({
        "project_id": project_id,
        "unsigned_bytes": len(unsigned_hex) // 2,
        "signed_bytes": len(signed_bytes),
        "signed_cbor_path": str(out_path),
        "payload": payload,
    }, indent=2))


if __name__ == "__main__":
    main()
