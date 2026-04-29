"""
Full Andamio course loop via Atlas (no gateway).

Steps:
  1. Mint access token  — user wallet   (admin already minted)
  2. Create course      — admin
  3. Add module         — admin (as teacher)
  4. Commit assignment  — user
  5. Assess assignment  — admin (as teacher)
  6. Claim credential   — user

Waits 60s between on-chain steps to give preprod time to confirm.
Run with:
    python full_loop_atlas.py
"""
import hashlib
import json
import time

import requests
from andamio_tx_atlas import Wallet, build_tx, sign_tx, submit_tx

WAIT = 60  # seconds between steps


# ---------- SLT hash (mirrors andamioscan/internal/utils/hashslts) ----------

def _append_byte_string(buf: bytearray, data: bytes) -> bytearray:
    n = len(data)
    if n <= 23:
        buf.append(0x40 + n)
    elif n <= 255:
        buf += bytes([0x58, n])
    else:
        buf += bytes([0x59, n >> 8, n & 0xFF])
    buf += data
    return buf

def _append_plutus_builtin_byte_string(buf: bytearray, data: bytes) -> bytearray:
    chunk = 64
    if len(data) <= chunk:
        return _append_byte_string(buf, data)
    buf.append(0x5f)
    for i in range(0, len(data), chunk):
        buf = _append_byte_string(buf, data[i:i+chunk])
    buf.append(0xFF)
    return buf

def hash_slts(slts: list[str]) -> str:
    buf = bytearray([0x9F])
    for s in slts:
        buf = _append_plutus_builtin_byte_string(buf, s.encode())
    buf.append(0xFF)
    import hashlib
    from hashlib import blake2b
    h = blake2b(bytes(buf), digest_size=32)
    return h.hexdigest()


# ---------- helpers ----------

def step(n: int, label: str):
    print(f"\n{'='*60}", flush=True)
    print(f"  STEP {n}: {label}", flush=True)
    print(f"{'='*60}", flush=True)

def run(endpoint: str, payload: dict, signer: Wallet) -> dict:
    result = {}
    print(f"  → BUILD  {endpoint}", flush=True)
    resp = build_tx(endpoint, payload)
    extras = {k: v for k, v in resp.items() if k != "unsigned_tx"}
    if extras:
        print(f"  → extras: {extras}", flush=True)
    signed = sign_tx(resp["unsigned_tx"], signer)
    print(f"  → SIGN   {len(signed)} bytes", flush=True)
    tx_hash = submit_tx(signed)
    print(f"  → SUBMIT tx_hash={tx_hash}", flush=True)
    result = {"tx_hash": tx_hash, **extras}
    return result

def wait(label: str):
    print(f"\n  ⏳ waiting {WAIT}s for '{label}' to confirm on-chain ...", flush=True)
    time.sleep(WAIT)


# ---------- main ----------

def main():
    admin = Wallet.load("admin")
    user  = Wallet.load("user")

    # Aliases
    admin_alias = "AdminCharlie"
    user_alias  = "UserCharlie"

    # ------------------------------------------------------------------ 1
    step(1, "Mint access token — user")
    r1 = run(
        "/v2/tx/global/user/access-token/mint",
        {"alias": user_alias, "initiator_data": user.address},
        user,
    )
    print(f"  ✓ user access token minted: {r1['tx_hash']}", flush=True)
    wait("user access token")

    # ------------------------------------------------------------------ 2
    step(2, "Create course — admin")
    r2 = run(
        "/v2/tx/instance/owner/course/create",
        {
            "alias": admin_alias,
            "teachers": [admin_alias],
            "initiator_data": {
                "change_address": admin.address,
                "used_addresses": [admin.address],
            },
        },
        admin,
    )
    course_id = r2.get("course_id")
    print(f"  ✓ course created: course_id={course_id}", flush=True)
    wait("course creation")

    # Fetch student_state_id from andamioscan (needed for allowed_student_state_ids on modules)
    details = requests.get(
        f"http://localhost:8080/api/v2/courses/{course_id}/details", timeout=15
    ).json()
    student_state_id = details["student_state_id"]
    print(f"  → student_state_id={student_state_id}", flush=True)

    # ------------------------------------------------------------------ 3
    step(3, "Add module — admin as teacher")
    slts = [
        "I can explain the Andamio Protocol architecture",
        "I can describe UTxO-based state machines",
        "I can identify Andamio transaction types",
    ]
    slt_hash = hash_slts(slts)
    print(f"  → slt_hash={slt_hash}", flush=True)

    r3 = run(
        "/v2/tx/course/teacher/modules/manage",
        {
            "alias": admin_alias,
            "course_id": course_id,
            "initiator_data": {
                "change_address": admin.address,
                "used_addresses": [admin.address],
            },
            "modules_to_add": [{
                "allowed_student_state_ids": [student_state_id],
                "prereq_slt_hashes": [],
                "slts": slts,
            }],
            "modules_to_update": [],
            "modules_to_remove": [],
        },
        admin,
    )
    print(f"  ✓ module added: {r3['tx_hash']}", flush=True)
    wait("module addition")

    # ------------------------------------------------------------------ 4
    step(4, "Commit assignment — user")
    r4 = run(
        "/v2/tx/course/student/assignment/commit",
        {
            "alias": user_alias,
            "course_id": course_id,
            "slt_hash": slt_hash,
            "assignment_info": "Completed module 1 — UTxO and Andamio protocol study",
            "initiator_data": {
                "change_address": user.address,
                "used_addresses": [user.address],
            },
        },
        user,
    )
    print(f"  ✓ assignment committed: {r4['tx_hash']}", flush=True)
    wait("assignment commit")

    # ------------------------------------------------------------------ 5
    step(5, "Assess assignment — admin as teacher")
    r5 = run(
        "/v2/tx/course/teacher/assignments/assess",
        {
            "alias": admin_alias,
            "course_id": course_id,
            "initiator_data": {
                "change_address": admin.address,
                "used_addresses": [admin.address],
            },
            "assignment_decisions": [{"alias": user_alias, "outcome": "accept"}],
        },
        admin,
    )
    print(f"  ✓ assignment assessed (accepted): {r5['tx_hash']}", flush=True)
    wait("assessment")

    # ------------------------------------------------------------------ 6
    step(6, "Claim credential — user")
    r6 = run(
        "/v2/tx/course/student/credential/claim",
        {
            "alias": user_alias,
            "course_id": course_id,
            "initiator_data": {
                "change_address": user.address,
                "used_addresses": [user.address],
            },
        },
        user,
    )
    print(f"  ✓ credential claimed: {r6['tx_hash']}", flush=True)

    # ------------------------------------------------------------------ summary
    print(f"\n{'='*60}", flush=True)
    print("  FULL LOOP COMPLETE", flush=True)
    print(f"{'='*60}", flush=True)
    summary = {
        "course_id":               course_id,
        "slt_hash":                slt_hash,
        "user_access_token_tx":    r1["tx_hash"],
        "course_create_tx":        r2["tx_hash"],
        "module_add_tx":           r3["tx_hash"],
        "assignment_commit_tx":    r4["tx_hash"],
        "assignment_assess_tx":    r5["tx_hash"],
        "credential_claim_tx":     r6["tx_hash"],
    }
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
