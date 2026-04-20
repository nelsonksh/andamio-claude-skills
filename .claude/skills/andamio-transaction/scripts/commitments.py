"""
Persistent store for student assignment commitments.

A commitment is a student pledging evidence against a course module (slt_hash).
The on-chain record is the tx itself; this local store makes it easy to answer
"has Bob committed to M1 on course X, and what did he submit?" without
re-querying the Gateway.

Storage: wallets/commitments.json, shape:
    {
      "<student_wallet>": {
        "<course_id>": {
          "<slt_hash>": {
            "alias": ...,
            "assignment_info": ...,
            "tx_hash": ...,
            "created_at": ...,
            "status": "submitted" | "accepted" | "refused"   # updated when assessed
          }
        }
      }
    }
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from andamio_tx import PROJECT_ROOT

PATH = PROJECT_ROOT / "wallets" / "commitments.json"


def _load() -> dict[str, Any]:
    if not PATH.exists():
        return {}
    return json.loads(PATH.read_text())


def _save(data: dict[str, Any]) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(data, indent=2, sort_keys=True))


def record_commit(student_wallet: str, course_id: str, slt_hash: str, *,
                  alias: str, assignment_info: str, tx_hash: str,
                  created_at: str | None = None) -> dict[str, Any]:
    data = _load()
    course_rec = data.setdefault(student_wallet, {}).setdefault(course_id, {})

    # A student can only hold ONE active commitment per course at a time. Any
    # prior commitment still in `submitted` or `refused` is released by this
    # new commit (assignment lifecycle scenario 3 — "leave by committing to
    # another assignment"). Mark them `left` locally to mirror chain state.
    for prior_hash, prior_rec in course_rec.items():
        if prior_hash == slt_hash:
            continue
        if prior_rec.get("status") in ("submitted", "refused"):
            prior_rec["status"] = "left"
            prior_rec["left_by_tx"] = tx_hash

    rec = {
        "alias": alias,
        "assignment_info": assignment_info,
        "tx_hash": tx_hash,
        "status": "submitted",
    }
    if created_at:
        rec["created_at"] = created_at
    course_rec[slt_hash] = rec
    _save(data)
    return rec


def update_status(student_wallet: str, course_id: str, slt_hash: str,
                  status: str, *, assessment_tx: str | None = None) -> dict[str, Any] | None:
    """Called after an assessment tx to flip status to accepted/refused."""
    data = _load()
    rec = data.get(student_wallet, {}).get(course_id, {}).get(slt_hash)
    if rec is None:
        return None
    rec["status"] = status
    if assessment_tx:
        rec["assessment_tx"] = assessment_tx
    _save(data)
    return rec


def get(student_wallet: str, course_id: str, slt_hash: str) -> dict[str, Any]:
    return _load().get(student_wallet, {}).get(course_id, {}).get(slt_hash, {})


def all_for_student(student_wallet: str) -> dict[str, dict[str, dict[str, Any]]]:
    return _load().get(student_wallet, {})


def all_commitments() -> dict[str, Any]:
    return _load()


if __name__ == "__main__":
    print(json.dumps(all_commitments(), indent=2))
