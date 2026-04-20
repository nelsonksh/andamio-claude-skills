# andamio-claude-skills

A preprod sandbox and a collection of [Claude Code](https://docs.claude.com/claude-code) skills for driving [Andamio](https://andamio.io) protocol transactions on Cardano end-to-end.

The skills wrap every supported Andamio `/v2/tx/...` endpoint behind a single five-step flow:

```
BUILD → SIGN → SUBMIT → REGISTER → TRACK
```

so adding a new transaction type is a thin CLI + a docstring, not another reimplementation of the plumbing.

## What's in here

- `.claude/skills/andamio-transaction/` — the main skill. Covers course flows (create, manage modules, commit assignments, assess, claim credentials) and project flows (create, manage tasks, fund treasury, commit, task action / leave, assess, claim project credentials). See [`SKILL.md`](.claude/skills/andamio-transaction/SKILL.md) for the full catalogue and protocol notes.
- `.claude/skills/generate-cardano-wallet/` — generate preprod wallets (payment + stake keys, addresses) via PyCardano.
- `.claude/skills/check-address-balance/` — query Blockfrost for ADA + native asset balances.
- `wallets/` — local skeys, addresses, and `identities.json` (alias ↔ wallet ↔ access-token mapping). Gitignored.
- `logs/` — per-transaction run logs with the unsigned cbor, signed cbor, tx hash, register response, and (if `--track`) the Gateway poll trace. Gitignored.
- `reference/` — Andamio OpenAPI spec.

## Prerequisites

- Python 3.11+ with the deps in `requirements.txt` (`pycardano`, `requests`, `python-dotenv`).
- Node.js 20+ for the MeshJS signer fallback (only used by transactions that register a stake script — currently `project_create`, first contributor `commit_task`, and contributor `claim_project_credentials`). Install it once with `npm install` inside `.claude/skills/andamio-transaction/scripts/mesh-signer/`.
- API keys in `.env` (see [`.env.example`](.env.example)):
  - `ANDAMIO_API_KEY` — preprod Andamio Gateway key
  - `BLOCKFROST_PROJECT_ID` — preprod Blockfrost key (used for chain submit + post-tx confirmation polls)

## Usage

### From a Claude Code session

The skill auto-loads. Just ask in plain English:

> "Mint an access token for a new wallet called bob"
> "Create a project called eUTxO Bootcamp owned by admin"
> "Commit bob to the first task on project 02d703e5..."
> "Have admin refuse bob's submission"
> "Bob, leave the project and claim your credentials"

Claude resolves the right script, fetches state IDs from the public endpoints, signs with the appropriate backend, and tells you the resulting tx hash.

### Direct CLI

Every script self-documents:

```bash
python .claude/skills/andamio-transaction/scripts/commit_task.py --help
```

Every CLI follows the same shape: `--<role>` (signer wallet name from `wallets/`), `--<instance-id>` (course or project), task-specific args, optional `--track` to poll the Gateway until it confirms.

## Conventions

- One alias per wallet, recorded in `wallets/identities.json` after the access-token mint. Every subsequent tx that needs auth resolves it through `identities.get_alias(<wallet>)` — never hand-pass aliases on the CLI.
- Course-scoped txs use `course_id` as the register `instance_id`; project-scoped txs use `project_id`. The `andamio_tx.run_flow()` wrapper takes care of this.
- `track --track` waits for the Gateway's Andamioscan-sync cycle (minutes). To just confirm a tx is on-chain before building a follow-up that spends the same state UTxO, poll Blockfrost — much faster.

See [`CLAUDE.md`](CLAUDE.md) for the conventions Claude should follow when working in this repo, and [`SKILL.md`](.claude/skills/andamio-transaction/SKILL.md) for the full Andamio protocol notes (gotchas, glossary, signing backends, divergences between course and project endpoints).

## Network

Preprod only. None of this is configured for mainnet — the API URL, Blockfrost endpoint, and `CARDANO_NETWORK=preprod` in `.env` are all preprod-specific.
