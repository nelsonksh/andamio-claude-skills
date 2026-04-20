"""
Persistent identity store for the project's wallets.

Maps wallet name -> identity record. Any Andamio transaction type that needs
to reference a previously-minted alias, policy id, or related on-chain data
should read/write through here so nothing has to be remembered by the user
between sessions.

Storage file:  ./wallets/identities.json
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from andamio_tx import PROJECT_ROOT

IDENTITIES_PATH = PROJECT_ROOT / "wallets" / "identities.json"


def _load_raw() -> dict[str, dict[str, Any]]:
    if not IDENTITIES_PATH.exists():
        return {}
    return json.loads(IDENTITIES_PATH.read_text())


def _save_raw(data: dict[str, dict[str, Any]]) -> None:
    IDENTITIES_PATH.parent.mkdir(parents=True, exist_ok=True)
    IDENTITIES_PATH.write_text(json.dumps(data, indent=2, sort_keys=True))


def get(wallet: str) -> dict[str, Any]:
    """Return the identity record for a wallet (empty dict if none)."""
    return _load_raw().get(wallet, {})


def get_alias(wallet: str) -> str | None:
    return get(wallet).get("alias")


def all_identities() -> dict[str, dict[str, Any]]:
    return _load_raw()


def upsert(wallet: str, **fields: Any) -> dict[str, Any]:
    """Merge the given fields into the wallet's identity record. Returns the merged record."""
    data = _load_raw()
    record = data.setdefault(wallet, {})
    record.update({k: v for k, v in fields.items() if v is not None})
    _save_raw(data)
    return record


def record_access_token_mint(wallet: str, alias: str, address: str,
                             tx_hash: str, minted_at: str | None = None,
                             policy_id: str | None = None) -> dict[str, Any]:
    """Record a successful access-token mint for a wallet. Idempotent — safe to re-call."""
    patch: dict[str, Any] = {
        "alias": alias,
        "address": address,
        "access_token": {
            k: v for k, v in {
                "tx_hash": tx_hash,
                "minted_at": minted_at,
                "policy_id": policy_id,
            }.items() if v is not None
        },
    }
    return upsert(wallet, **patch)


if __name__ == "__main__":
    # `python identities.py` prints the current store — handy for quick inspection.
    print(json.dumps(all_identities(), indent=2))
