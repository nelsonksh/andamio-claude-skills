# Repo conventions for Claude

This file is repo-wide guidance. Skill-specific protocol knowledge (endpoints, gotchas, the BUILD→SIGN→SUBMIT→REGISTER→TRACK flow, course vs project divergences) lives in [`.claude/skills/andamio-transaction/SKILL.md`](.claude/skills/andamio-transaction/SKILL.md) — read that first when working on any transaction.

## Secrets and identity

- **Never commit anything from `wallets/`.** It contains live preprod skeys. The whole directory is gitignored.
- **Never commit `.env`.** Use `.env.example` as the template.
- The `wallets/identities.json` file maps wallet name → access-token alias / address / mint tx. Always go through `identities.get_alias(<wallet>)` to resolve a signer's alias for an Andamio payload — don't hardcode aliases on the CLI.

## Andamio API basics

- Base URL: `ANDAMIO_API_URL` from `.env`. The OpenAPI spec declares `basePath: /api`, so every `/v2/...` path is actually served at `/api/v2/...`. Use `andamio_tx._andamio_url()` — don't hand-build URLs.
- Every write endpoint requires an `x-api-key` header (Gateway key, also from `.env`).
- The Gateway's `/v2/tx/register` is mandatory after submit — it's how Andamioscan starts indexing the tx. Skipping it means the tx exists on-chain but is invisible to anyone reading the API.

## Adding a new transaction

1. Read the relevant section of `reference/andamio-openapi.json` to find the request schema.
2. Copy `scripts/mint_access_token.py` (the simplest template) and adapt: change the endpoint, tx_type, payload shape.
3. Resolve the signer's alias via `identities.get_alias(args.<wallet>)`.
4. Use `run_flow()` from `andamio_tx` for the standard pycardano path. If the tx registers a stake script (the validator complains about witness layout, or build/submit fails with no Plutus trace), fall back to the MeshJS signer — see SKILL.md § Signing backends.
5. Add a one-line entry under SKILL.md § Files documenting endpoint, tx_type, signer choice, and any divergence from analogous flows.

## Sequential transactions on the same state UTxO

Most "course state" or "contributor state" tx pairs need the first tx to be on-chain before the second one can build. The Gateway `track` waits minutes; for a fast confirmation poll Blockfrost's `/txs/{hash}` instead — returns 200 in ~15s on preprod.

## Things confirmed empirically (and worth remembering)

These are non-obvious behaviors discovered through testing — captured here so we don't re-derive them:

- **Project leave requires omitting `project_info` entirely.** Empty string is interpreted as "update info to empty", not "leave". `task_action.py --leave` enforces this; `--info ""` would be the update-with-empty path.
- **Project commit does NOT auto-release a prior commitment** (course `assignment/commit` does). Contributor must `task_action --leave` first, then commit to the next task.
- **Project credential claim requires no active commitment.** Returns `422 STATE_ERROR: "Contributor is committed."` otherwise. So leaving-by-claiming on projects is two txs, not one (course `credential/claim` bundles the leave).
- **Project `assess` outcome `deny` is gated on `expiration_posix` having passed.** Pre-expiration deny attempts are rejected by the validator. Use `manage_tasks --expires-minutes` for short-window tests.
- **Task `lovelace_amount` floor is 2 ADA** — that's the min-UTxO for the task's datum-carrying output, not a reward. Recovered when the task is removed/completed.
- **`expiration_posix` is in milliseconds**, not seconds (the schema example is 13 digits).

## Don't

- Don't `cd wallets/` and `git add` anything — even `.json` files there contain on-chain pointers we may want to keep local.
- Don't commit `logs/` — contains tx cbor and is regenerated on every run.
- Don't change `andamio_tx._andamio_url()` to skip the `/api` prefix; some Gateway endpoints accept the bare path and silently misbehave instead of returning 404.
