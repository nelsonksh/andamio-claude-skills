---
name: check-address-balance
description: Check the ADA and token balance of Cardano preprod addresses via the Blockfrost API. Use this skill whenever the user wants to verify funds, confirm faucet receipts, or inspect what's at an address — triggers on phrases like "check the balance", "did the funds arrive", "how much ADA does admin have", "confirm wallet is funded", "what's on this address", "verify the transaction settled".
---

# Check Address Balance

Queries Blockfrost for the current on-chain balance (ADA + any native tokens) of one or more Cardano preprod addresses. Handles three input modes so you don't need to copy-paste addresses around.

## When to use

- Confirming a faucet top-up or a tADA transfer landed
- Checking collateral UTxOs are in place before building a transaction
- Listing balances of all project wallets in one shot
- Verifying a transaction settled and moved funds as expected

## How to run

From the project root:

```bash
# All wallets in ./wallets/ (default)
python3 .claude/skills/check-address-balance/scripts/check_balance.py

# Specific wallet names (reads ./wallets/<name>.addr)
python3 .claude/skills/check-address-balance/scripts/check_balance.py admin user

# Raw bech32 addresses (anything starting with "addr")
python3 .claude/skills/check-address-balance/scripts/check_balance.py addr_test1vp...
```

Output shows total ADA, lovelace count, and any native tokens per address. Addresses that have never seen on-chain activity print `no on-chain activity yet` — Blockfrost returns 404 for unfunded addresses, which the script handles gracefully.

## Prerequisites

Reads `BLOCKFROST_PROJECT_ID` and `BLOCKFROST_URL` from `./.env` at the project root. The .env is already populated in this project — no setup needed. If you see `ERROR: BLOCKFROST_PROJECT_ID not set`, check that `.env` exists at the repo root and contains the key.

Requires `requests` (installed transitively with `pycardano`). If missing: `pip3 install requests`.

## Notes on interpreting output

- **1 ADA = 1,000,000 lovelace.** The script shows both.
- A funded wallet used for Andamio testing typically has **one large UTxO for spending** and **one ~5 ADA UTxO reserved as collateral**. The balance endpoint aggregates these — to see individual UTxOs you'd need `/addresses/{addr}/utxos` (not covered by this skill; extend if needed).
- If a balance looks wrong right after a transaction, wait ~20s and re-run. Blockfrost lags the tip slightly.
