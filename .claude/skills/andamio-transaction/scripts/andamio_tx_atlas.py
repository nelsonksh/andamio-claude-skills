"""
Atlas-direct transaction flow (no gateway, no API key).

Flow:
    1. BUILD   — POST to Atlas at localhost:8081 -> unsigned CBOR
    2. SIGN    — sign with PyCardano payment.skey
    3. SUBMIT  — POST CBOR to Maestro preprod relay

No REGISTER or TRACK steps — poll andamioscan at localhost:8080 to confirm indexing.
Dolos is used only for confirmation polling, not for submission (Dolos is passive
sync-only and does not relay TXs to the Cardano P2P network).
"""
from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import requests
from pycardano import (
    PaymentSigningKey,
    PaymentVerificationKey,
    Transaction,
    TransactionWitnessSet,
    VerificationKeyWitness,
)

PROJECT_ROOT = Path(__file__).resolve().parents[4]
WALLETS_DIR = PROJECT_ROOT / "wallets"

ATLAS_URL     = os.environ.get("ATLAS_URL",     "http://localhost:8081")
DOLOS_URL     = os.environ.get("DOLOS_URL",     "http://localhost:3000")
MAESTRO_URL   = os.environ.get("MAESTRO_URL",   "https://preprod.gomaestro-api.org/v1/txmanager")
MAESTRO_TOKEN = os.environ.get("MAESTRO_TOKEN",  "CCwi2usYS0BKDhDHSH04a0Isly31J4wy")


# ---------- wallet ----------

@dataclass
class Wallet:
    name: str
    address: str
    payment_skey: PaymentSigningKey
    payment_vkey: PaymentVerificationKey

    @classmethod
    def load(cls, name: str, wallets_dir: Path | None = None) -> "Wallet":
        d = wallets_dir or WALLETS_DIR
        skey = PaymentSigningKey.load(str(d / f"{name}.payment.skey"))
        vkey = PaymentVerificationKey.from_signing_key(skey)
        addr = (d / f"{name}.addr").read_text().strip()
        return cls(name=name, address=addr, payment_skey=skey, payment_vkey=vkey)


# ---------- steps ----------

def build_tx(endpoint: str, payload: dict) -> dict:
    """POST to Atlas. Returns full JSON response (includes unsigned_tx)."""
    url = f"{ATLAS_URL}{endpoint}"
    r = requests.post(url, json=payload, headers={"Content-Type": "application/json"}, timeout=30)
    if not r.ok:
        raise RuntimeError(f"BUILD failed {r.status_code} {url}\n{r.text}")
    data = r.json()
    if not data.get("unsigned_tx"):
        raise RuntimeError(f"BUILD response missing unsigned_tx: {data}")
    return data


def sign_tx(unsigned_cbor_hex: str, wallet: Wallet) -> bytes:
    """Attach a VerificationKeyWitness. Returns signed CBOR bytes."""
    tx = Transaction.from_cbor(bytes.fromhex(unsigned_cbor_hex))
    sig = wallet.payment_skey.sign(tx.transaction_body.hash())
    witness = VerificationKeyWitness(wallet.payment_vkey, sig)
    ws = tx.transaction_witness_set or TransactionWitnessSet()
    existing = list(ws.vkey_witnesses or [])
    if not any(w.vkey == wallet.payment_vkey for w in existing):
        existing.append(witness)
    ws.vkey_witnesses = existing
    tx.transaction_witness_set = ws
    return tx.to_cbor()


def submit_tx(signed_cbor: bytes) -> str:
    """POST signed CBOR to Maestro preprod relay. Returns tx_hash."""
    r = requests.post(
        MAESTRO_URL, data=signed_cbor,
        headers={"Content-Type": "application/cbor", "api-key": MAESTRO_TOKEN},
        timeout=30,
    )
    if r.status_code not in (200, 202):
        raise RuntimeError(f"SUBMIT failed {r.status_code}\n{r.text}")
    return r.text.strip().strip('"')


# ---------- one-shot ----------

def run_flow(endpoint: str, payload: dict, signer: Wallet, label: str = "") -> dict:
    """BUILD → SIGN → SUBMIT. Returns dict with tx_hash and build_response."""
    tag = label or endpoint.rsplit("/", 1)[-1]

    print(f"[1/3] BUILD  {endpoint}", flush=True)
    build_resp = build_tx(endpoint, payload)
    unsigned_cbor = build_resp["unsigned_tx"]
    extras = {k: v for k, v in build_resp.items() if k != "unsigned_tx"}
    print(f"      {len(unsigned_cbor)//2} bytes unsigned", flush=True)
    if extras:
        print(f"      build extras: {extras}", flush=True)

    print(f"[2/3] SIGN   wallet={signer.name} ({signer.address[:20]}...)", flush=True)
    signed_cbor = sign_tx(unsigned_cbor, signer)
    print(f"      {len(signed_cbor)} bytes signed", flush=True)

    print(f"[3/3] SUBMIT to Maestro", flush=True)
    tx_hash = submit_tx(signed_cbor)
    print(f"      tx_hash: {tx_hash}", flush=True)
    print(f"\nTrack on andamioscan: http://localhost:8080", flush=True)

    return {"tx_hash": tx_hash, "build_response": build_resp, "extras": extras}
