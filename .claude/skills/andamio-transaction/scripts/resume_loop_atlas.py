"""Resume the full loop from step 3 — course already created."""
import json, time, requests
from andamio_tx_atlas import Wallet, build_tx, sign_tx, submit_tx
from full_loop_atlas import step, run, wait, hash_slts

COURSE_ID        = "578ec642fc5b1fa467f76a7fb86a02f4ecbd7d54410651043cd2ed6c"
STUDENT_STATE_ID = "02a2fa3305da7c46cfebc702a5bf7c89d54924210b41e354dde25919"
ADMIN_ALIAS      = "AdminCharlie"
USER_ALIAS       = "UserCharlie"

def main():
    admin = Wallet.load("admin")
    user  = Wallet.load("user")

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
            "alias": ADMIN_ALIAS,
            "course_id": COURSE_ID,
            "initiator_data": {"change_address": admin.address, "used_addresses": [admin.address]},
            "modules_to_add": [{"allowed_student_state_ids": [STUDENT_STATE_ID], "prereq_slt_hashes": [], "slts": slts}],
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
            "alias": USER_ALIAS,
            "course_id": COURSE_ID,
            "slt_hash": slt_hash,
            "assignment_info": "Completed module 1 — UTxO and Andamio protocol study",
            "initiator_data": {"change_address": user.address, "used_addresses": [user.address]},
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
            "alias": ADMIN_ALIAS,
            "course_id": COURSE_ID,
            "initiator_data": {"change_address": admin.address, "used_addresses": [admin.address]},
            "assignment_decisions": [{"alias": USER_ALIAS, "outcome": "accept"}],
        },
        admin,
    )
    print(f"  ✓ assignment assessed: {r5['tx_hash']}", flush=True)
    wait("assessment")

    # ------------------------------------------------------------------ 6
    step(6, "Claim credential — user")
    r6 = run(
        "/v2/tx/course/student/credential/claim",
        {
            "alias": USER_ALIAS,
            "course_id": COURSE_ID,
            "initiator_data": {"change_address": user.address, "used_addresses": [user.address]},
        },
        user,
    )
    print(f"  ✓ credential claimed: {r6['tx_hash']}", flush=True)

    print(f"\n{'='*60}", flush=True)
    print("  FULL LOOP COMPLETE", flush=True)
    print(f"{'='*60}", flush=True)
    print(json.dumps({
        "course_id": COURSE_ID, "slt_hash": slt_hash,
        "module_add_tx": r3["tx_hash"], "assignment_commit_tx": r4["tx_hash"],
        "assignment_assess_tx": r5["tx_hash"], "credential_claim_tx": r6["tx_hash"],
    }, indent=2), flush=True)

if __name__ == "__main__":
    main()
