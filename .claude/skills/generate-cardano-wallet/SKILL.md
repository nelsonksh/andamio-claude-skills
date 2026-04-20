---
name: generate-cardano-wallet
description: Generate Cardano preprod testnet wallets (payment + stake keys, enterprise bech32 address) using PyCardano. Use this skill whenever the user wants to create, generate, or set up new Cardano wallets/addresses/keys for testing — especially for Andamio protocol work. Triggers on phrases like "create a wallet", "generate a cardano address", "I need a new admin/user wallet", "set up test wallets", "make me some preprod addresses".
---

# Generate Cardano Wallet

Generates Cardano preprod testnet wallets with payment and stake keypairs plus an enterprise address. Existing wallets are preserved — the script skips any wallet whose `.addr` file already exists, so it's safe to re-run.

## When to use

- Setting up new test identities for Andamio preprod work (default: `admin` and `user`)
- Creating any named wallet(s) for Cardano preprod testing
- Re-reading existing wallet addresses without regenerating keys

## How to run

From the project root:

```bash
# Default: creates "admin" and "user" if they don't exist
python3 .claude/skills/generate-cardano-wallet/scripts/generate_wallet.py

# Custom names
python3 .claude/skills/generate-cardano-wallet/scripts/generate_wallet.py alice bob treasury
```

Keys land in `./wallets/` relative to the current working directory:

- `<name>.payment.skey` / `.payment.vkey` — payment keypair
- `<name>.stake.skey` / `.stake.vkey` — stake keypair (kept for future staking work; enterprise addresses don't use it)
- `<name>.addr` — bech32 address (starts with `addr_test1...` on preprod)

The script prints each address to stdout so you can relay it to the user for faucet funding.

## Prerequisites

`pycardano` must be installed. If `python3 -c "import pycardano"` fails, install it:

```bash
pip3 install pycardano
```

## Network

Hardcoded to `Network.TESTNET` (preprod/preview). If the user needs mainnet, ask before changing — mainnet wallet generation deserves an explicit confirmation because the keys control real funds.

## After running

Remind the user to fund the new addresses via the [Cardano preprod faucet](https://docs.cardano.org/cardano-testnets/tools/faucet/) before proceeding with transaction work.
