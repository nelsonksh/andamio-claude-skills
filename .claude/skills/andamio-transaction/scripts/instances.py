"""
Persistent store for on-chain instances created by this project.

Courses and projects each have an `instance_id` returned by their BUILD endpoint
(course_id / project_id). Future transactions reference them as `instance_id` on
/tx/register and in endpoint-specific payloads, so we persist them here once
they're minted.

Storage files (under ./wallets/):
    courses.json   — keyed by course_id
    projects.json  — keyed by project_id  (added when we support that flow)
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from andamio_tx import PROJECT_ROOT

COURSES_PATH = PROJECT_ROOT / "wallets" / "courses.json"
PROJECTS_PATH = PROJECT_ROOT / "wallets" / "projects.json"


def _load(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def _save(path: Path, data: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True))


# ---------- courses ----------


def record_course(course_id: str, *, alias: str, owner_wallet: str,
                  teachers: list[str], tx_hash: str,
                  created_at: str | None = None,
                  extra: dict[str, Any] | None = None) -> dict[str, Any]:
    data = _load(COURSES_PATH)
    record = data.get(course_id, {})
    record.update({
        "alias": alias,
        "owner_wallet": owner_wallet,
        "teachers": teachers,
        "tx_hash": tx_hash,
    })
    if created_at:
        record["created_at"] = created_at
    if extra:
        record.update(extra)
    data[course_id] = record
    _save(COURSES_PATH, data)
    return record


def get_course(course_id: str) -> dict[str, Any]:
    return _load(COURSES_PATH).get(course_id, {})


def find_course_by_alias(alias: str) -> tuple[str, dict[str, Any]] | None:
    for cid, rec in _load(COURSES_PATH).items():
        if rec.get("alias") == alias:
            return cid, rec
    return None


def all_courses() -> dict[str, dict[str, Any]]:
    return _load(COURSES_PATH)


# ---------- projects ----------


def record_project(project_id: str, *, alias: str, owner_wallet: str,
                   managers: list[str], course_prereqs: list,
                   tx_hash: str, created_at: str | None = None,
                   extra: dict[str, Any] | None = None) -> dict[str, Any]:
    data = _load(PROJECTS_PATH)
    record = data.get(project_id, {})
    record.update({
        "alias": alias,
        "owner_wallet": owner_wallet,
        "managers": managers,
        "course_prereqs": course_prereqs,
        "tx_hash": tx_hash,
    })
    if created_at:
        record["created_at"] = created_at
    if extra:
        record.update(extra)
    data[project_id] = record
    _save(PROJECTS_PATH, data)
    return record


def get_project(project_id: str) -> dict[str, Any]:
    return _load(PROJECTS_PATH).get(project_id, {})


def all_projects() -> dict[str, dict[str, Any]]:
    return _load(PROJECTS_PATH)


if __name__ == "__main__":
    print("=== courses ===")
    print(json.dumps(all_courses(), indent=2))
    print("=== projects ===")
    print(json.dumps(all_projects(), indent=2))
