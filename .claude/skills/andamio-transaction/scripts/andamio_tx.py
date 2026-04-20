"""
Reusable library for Andamio transaction flows.

Flow:
    1. BUILD    — POST <endpoint> to Andamio API with payload -> unsigned CBOR
    2. SIGN     — attach a VerificationKeyWitness from the wallet's payment.skey
    3. SUBMIT   — POST raw CBOR to Blockfrost /tx/submit -> tx_hash
    4. REGISTER — POST /v2/tx/register with {tx_hash, tx_type, ...} so the Gateway tracks it
    5. TRACK    — poll GET /v2/tx/status/{tx_hash} until `updated` / `failed` / `expired`

Designed to be imported by thin per-endpoint CLIs.
"""
from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests
from pycardano import (
    PaymentSigningKey,
    PaymentVerificationKey,
    Transaction,
    TransactionWitnessSet,
    VerificationKeyWitness,
)

PROJECT_ROOT = Path(__file__).resolve().parents[4]  # .../Andamio-Skills
SPEC_URL = "https://preprod.api.andamio.io/openapi/swagger.public.json"
SPEC_PATH = PROJECT_ROOT / "reference" / "andamio-openapi.json"
LOG_DIR = PROJECT_ROOT / "logs"

# The OpenAPI spec declares basePath: /api — every /v2/... path lives under it.
API_BASE_PATH = "/api"


# ---------- logging ----------


def _ts() -> str:
    return time.strftime("%H:%M:%S", time.localtime())


class Logger:
    """Writes to stderr AND a per-tx log file so the user can `tail -f` in another terminal."""
    def __init__(self, label: str):
        LOG_DIR.mkdir(exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
        self.path = LOG_DIR / f"tx-{stamp}-{label}.log"
        self.fp = open(self.path, "a", buffering=1)  # line-buffered
        self._log(f"=== session start  pid={os.getpid()} ===")

    def _log(self, msg: str):
        line = f"[{_ts()}] {msg}"
        print(line, file=sys.stderr, flush=True)
        self.fp.write(line + "\n")

    def __call__(self, msg: str):
        self._log(msg)

    def rename(self, new_label: str):
        """Rename the log file once we know the tx_hash."""
        new_path = self.path.with_name(self.path.stem + f"-{new_label}.log")
        self.fp.close()
        self.path.rename(new_path)
        self.path = new_path
        self.fp = open(self.path, "a", buffering=1)
        self._log(f"(log renamed to {self.path.name})")


# ---------- config ----------


@dataclass
class Config:
    andamio_url: str
    andamio_key: str
    blockfrost_url: str
    blockfrost_key: str

    @classmethod
    def load(cls) -> "Config":
        env = _load_dotenv(PROJECT_ROOT / ".env")
        missing = [
            k for k in ("ANDAMIO_API_KEY", "ANDAMIO_API_URL",
                        "BLOCKFROST_PROJECT_ID", "BLOCKFROST_URL") if not env.get(k)
        ]
        if missing:
            raise RuntimeError(f"Missing env vars in .env: {missing}")
        return cls(
            andamio_url=env["ANDAMIO_API_URL"].rstrip("/"),
            andamio_key=env["ANDAMIO_API_KEY"],
            blockfrost_url=env["BLOCKFROST_URL"].rstrip("/"),
            blockfrost_key=env["BLOCKFROST_PROJECT_ID"],
        )


def _load_dotenv(path: Path) -> dict:
    env = dict(os.environ)
    if not path.exists():
        return env
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()
    return env


# ---------- spec ----------


def refresh_spec() -> dict:
    """Re-download the OpenAPI spec and cache it on disk. Called once per session."""
    SPEC_PATH.parent.mkdir(parents=True, exist_ok=True)
    r = requests.get(SPEC_URL, timeout=15)
    r.raise_for_status()
    spec = r.json()
    SPEC_PATH.write_text(json.dumps(spec, indent=2))
    return spec


def load_spec(max_age_s: int = 3600) -> dict:
    """Return cached spec, refetching if missing or older than max_age_s."""
    if not SPEC_PATH.exists() or (time.time() - SPEC_PATH.stat().st_mtime) > max_age_s:
        return refresh_spec()
    return json.loads(SPEC_PATH.read_text())


# ---------- wallet ----------


@dataclass
class Wallet:
    name: str
    address: str
    payment_skey: PaymentSigningKey
    payment_vkey: PaymentVerificationKey

    @classmethod
    def load(cls, name: str, wallets_dir: Path | None = None) -> "Wallet":
        wallets_dir = wallets_dir or (PROJECT_ROOT / "wallets")
        skey = PaymentSigningKey.load(str(wallets_dir / f"{name}.payment.skey"))
        vkey = PaymentVerificationKey.from_signing_key(skey)
        addr = (wallets_dir / f"{name}.addr").read_text().strip()
        return cls(name=name, address=addr, payment_skey=skey, payment_vkey=vkey)


# ---------- the five steps ----------


def _andamio_url(cfg: Config, endpoint: str) -> str:
    """Prepend basePath (/api) if the caller passed a raw /v2/... path."""
    if endpoint.startswith(API_BASE_PATH):
        return f"{cfg.andamio_url}{endpoint}"
    return f"{cfg.andamio_url}{API_BASE_PATH}{endpoint}"


def build_tx(cfg: Config, endpoint: str, payload: dict) -> dict:
    """POST to an Andamio `/v2/tx/...` endpoint. Returns the full JSON response.

    All build endpoints include `unsigned_tx`; some also return identifiers like
    `course_id` or `project_id` that the caller needs downstream (e.g. as the
    `instance_id` on /tx/register, or to persist locally).
    """
    url = _andamio_url(cfg, endpoint)
    r = requests.post(
        url,
        json=payload,
        headers={"x-api-key": cfg.andamio_key, "Content-Type": "application/json"},
        timeout=30,
    )
    if not r.ok:
        raise RuntimeError(f"BUILD failed {r.status_code} {url}\n{r.text}")
    data = r.json()
    if not data.get("unsigned_tx"):
        raise RuntimeError(f"BUILD response missing unsigned_tx: {data}")
    return data


def sign_tx(unsigned_cbor_hex: str, wallet: Wallet) -> bytes:
    """Attach a VerificationKeyWitness from the wallet's payment skey. Returns signed CBOR bytes."""
    cbor_bytes = bytes.fromhex(unsigned_cbor_hex)
    tx = Transaction.from_cbor(cbor_bytes)

    signature = wallet.payment_skey.sign(tx.transaction_body.hash())
    witness = VerificationKeyWitness(wallet.payment_vkey, signature)

    ws = tx.transaction_witness_set or TransactionWitnessSet()
    existing = list(ws.vkey_witnesses or [])
    # Skip if this vkey has already signed (idempotent)
    if not any(w.vkey == wallet.payment_vkey for w in existing):
        existing.append(witness)
    ws.vkey_witnesses = existing
    tx.transaction_witness_set = ws

    return tx.to_cbor()


def submit_tx(cfg: Config, signed_cbor: bytes) -> str:
    """POST raw CBOR to Blockfrost /tx/submit. Returns tx_hash (hex string)."""
    url = f"{cfg.blockfrost_url}/tx/submit"
    r = requests.post(
        url,
        data=signed_cbor,
        headers={"project_id": cfg.blockfrost_key, "Content-Type": "application/cbor"},
        timeout=30,
    )
    if not r.ok:
        raise RuntimeError(f"SUBMIT failed {r.status_code}\n{r.text}")
    # Blockfrost returns the tx_hash as a bare JSON string
    return r.json() if r.headers.get("content-type","").startswith("application/json") else r.text.strip('"\n ')


def register_tx(cfg: Config, tx_hash: str, tx_type: str,
                instance_id: str | None = None,
                metadata: dict | None = None) -> dict:
    """POST /v2/tx/register so the Gateway starts polling Andamioscan."""
    body: dict[str, Any] = {"tx_hash": tx_hash, "tx_type": tx_type}
    if instance_id:
        body["instance_id"] = instance_id
    if metadata:
        body["metadata"] = metadata

    url = _andamio_url(cfg, "/v2/tx/register")
    r = requests.post(
        url,
        json=body,
        headers={"x-api-key": cfg.andamio_key, "Content-Type": "application/json"},
        timeout=30,
    )
    if not r.ok:
        raise RuntimeError(f"REGISTER failed {r.status_code}\n{r.text}")
    return r.json()


def get_tx_status(cfg: Config, tx_hash: str) -> dict | None:
    url = _andamio_url(cfg, f"/v2/tx/status/{tx_hash}")
    r = requests.get(url, headers={"x-api-key": cfg.andamio_key}, timeout=15)
    if r.status_code == 404:
        return None
    if not r.ok:
        raise RuntimeError(f"STATUS failed {r.status_code}\n{r.text}")
    return r.json()


def track_tx(cfg: Config, tx_hash: str,
             timeout_s: int = 900, initial_delay_s: int = 25,
             interval_s: int = 12, on_poll=None) -> dict:
    """Poll /v2/tx/status/{tx_hash} until terminal state. Returns the final status dict.

    Defaults: 15min timeout, 25s initial delay, 12s interval (matches spec guidance).
    Preprod Andamioscan lag can exceed 5min so the default timeout is generous.
    """
    terminal = {"updated", "failed", "expired"}
    time.sleep(initial_delay_s)

    deadline = time.time() + timeout_s
    last = None
    poll = 0
    while time.time() < deadline:
        poll += 1
        status = get_tx_status(cfg, tx_hash)
        if on_poll:
            on_poll(poll, status)
        if status is not None:
            last = status
            state = (status.get("state") or status.get("status") or "").lower()
            if state in terminal:
                return status
        time.sleep(interval_s)
    raise TimeoutError(f"Tracking timed out after {timeout_s}s. Last status: {last}")


# ---------- one-shot flow ----------


def run_flow(endpoint: str, payload: dict, tx_type: str, signer: Wallet,
             instance_id: str | None = None, metadata: dict | None = None,
             track: bool = False, verbose: bool = True) -> dict:
    """Execute BUILD → SIGN → SUBMIT → REGISTER → (optionally TRACK) as one call.

    `track` defaults to False: the first four steps complete in ~3s and the tx
    is on-chain before we return. Use the standalone `track_tx.py` CLI (or pass
    track=True) if you want to wait for the Gateway `updated` state.
    """
    cfg = Config.load()
    log = Logger(label=f"{tx_type}-{signer.name}")
    log(f"log file: {log.path}")
    log(f"tail it from another terminal with:  tail -f {log.path}")

    log(f"[1/5] BUILD  {endpoint}")
    build_resp = build_tx(cfg, endpoint, payload)
    unsigned_cbor = build_resp["unsigned_tx"]
    extras = {k: v for k, v in build_resp.items() if k != "unsigned_tx"}
    log(f"      unsigned cbor: {len(unsigned_cbor)//2} bytes")
    if extras:
        log(f"      build returned: {extras}")

    # Auto-populate instance_id from the build response if the caller didn't pass one
    # (course_create returns course_id, project_create returns project_id, etc.)
    if instance_id is None:
        instance_id = extras.get("course_id") or extras.get("project_id")

    log(f"[2/5] SIGN   with wallet '{signer.name}' ({signer.address[:20]}...)")
    signed_cbor = sign_tx(unsigned_cbor, signer)
    log(f"      signed cbor:   {len(signed_cbor)} bytes")

    log(f"[3/5] SUBMIT to Blockfrost")
    tx_hash = submit_tx(cfg, signed_cbor)
    log(f"      tx_hash: {tx_hash}")
    log.rename(tx_hash[:12])

    log(f"[4/5] REGISTER tx_type={tx_type}  instance_id={instance_id or '-'}")
    reg = register_tx(cfg, tx_hash, tx_type, instance_id=instance_id, metadata=metadata)
    log(f"      registered: {reg.get('state') or reg.get('status')}")

    result = {
        "tx_hash": tx_hash,
        "build_response": build_resp,
        "build_unsigned_bytes": len(unsigned_cbor) // 2,
        "instance_id": instance_id,
        "register": reg,
        "log_file": str(log.path),
    }

    if track:
        log(f"[5/5] TRACK  (initial 25s, then every 12s, timeout 15min)")

        def on_poll(n, s):
            state = s.get("state") if s else "(not indexed yet)"
            extra = f"  not_indexed_count={s.get('not_indexed_count')}" if s else ""
            log(f"      poll #{n:<2d}  state={state}{extra}")

        final = track_tx(cfg, tx_hash, on_poll=on_poll)
        result["final_status"] = final

    return result
