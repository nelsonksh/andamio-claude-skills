---
name: andamio-transaction
description: Execute Andamio protocol transactions end-to-end (BUILD → SIGN → SUBMIT → REGISTER → TRACK) against the preprod API. Use this skill whenever the user asks to mint, commit, claim, assess, manage, create, enroll, or update anything on the Andamio protocol — triggers on phrases like "mint an access token", "commit to the assignment", "claim that credential", "register the course module", "submit a task", "add funds to treasury", or any request that corresponds to a `/v2/tx/...` endpoint in the Andamio API. Also use this skill when the user wants to add support for a NEW Andamio transaction endpoint.
---

# Andamio Transaction Skill

Executes the complete five-step Andamio transaction flow from a single Python call. Every on-chain action on Andamio follows the same pattern — this skill captures it once so new transaction types only need a thin wrapper.

## Glossary — same thing, different names

Andamio's API uses overlapping vocabulary depending on which role/endpoint is talking. These all refer to the same on-chain entity:

- **module** ≡ **slt** ≡ **assignment** ≡ **task**
  - A module is a learning unit. Its on-chain identifier is the **`slt_hash`** — a blake2b hash of its SLT strings (deterministic: re-adding a removed module with identical `slts` produces the same hash).
  - When a student proves they learned it, the same module is called an **assignment** (endpoints under `/assignment/...` identify it by `slt_hash`).
  - On project endpoints it's called a **task** (`tasks_manage`, `task_submit`, `task_assess` — same pattern, different instance type).
  - DB-side there's also **`course_module_code`** — a human-readable string (e.g. "101"). Some list endpoints return both; write flows always use `slt_hash`.
- **SLT** = Student Learning Target — a plain-text statement like "Explain the eUTxO model". A module is effectively a list of SLTs. `MintModuleV2.slts` takes free-form strings (no hex/hash required — the chain hashes them).
- **student_state_id** — per-course identifier returned by `GET /v2/course/user/course/get/{course_id}`. Needed as `allowed_student_state_ids` on every module create/update. Not a "student ID" despite the name; it's the course's student-state validator hash.
- **alias** — overloaded! In access-token mint payloads it's the *new* name being minted. In every other tx (`course/create`, `modules/manage`, `assignment/commit`, ...) it's the *signer's existing* access-token alias, used for auth only. It is NEVER a name for the thing being created — courses are identified by `course_id`, not a human name.
- **instance_id** — umbrella term on `/v2/tx/register`. For course-scoped txs it's `course_id`; for project-scoped txs it's `project_id`.

## Assignment commitment lifecycle

Once a student commits to an assignment, the commitment UTxO can only be resolved in one of four ways. Each has implications for what local state and next steps look like:

1. **Teacher accepts** (`assess` with `outcome=accept`) — commitment status → `accepted`. The student has proven this SLT; credential claiming becomes available.
2. **Teacher refuses** (`assess` with `outcome=refuse`) — the on-chain `assignment_info` is wiped to an empty string but the commitment UTxO still exists under the student. Status → `refused`. The student keeps the commitment slot and can later replace the evidence (re-commit flow) rather than starting from scratch.
3. **Student leaves by committing to a different assignment** — submitting a new `assignment/commit` for another `slt_hash` releases the prior commitment. Useful when a student wants to switch focus without waiting for teacher assessment.
4. **Student leaves by claiming credentials / completing the course** — claiming credentials for SLTs earned (e.g. claiming M1 after accept) wraps up the student's active commitment and exits the course.

Endpoints for (3) and (4) are `/v2/tx/course/student/assignment/commit` (the same commit endpoint; the chain logic releases the prior UTxO) and `/v2/tx/course/student/credential/claim` (`tx_type=credential_claim`).

## Critical gotchas

- **`allowed_student_state_ids` on update REPLACES, not merges.** If you omit it on `modules_to_update`, the on-chain list is wiped. Always fetch the course's current `student_state_id` and include it.
- **`alias` in create/manage payloads is the signer's auth alias.** First time I saw `BUILD 404 "No access token with alias: ..."`, the cause was passing a course name where the signer's alias was expected. `create_course.py` auto-resolves from the owner wallet via `identities.get_alias()` — follow that pattern for any new tx type.
- **API basePath is `/api`.** The OpenAPI spec declares `basePath: /api`, so every `/v2/...` path is actually served at `/api/v2/...`. `andamio_tx._andamio_url()` handles this; don't hand-build URLs.
- **Track waits for Gateway `updated`, not on-chain confirmation.** `track_tx.py` polls `/v2/tx/status/{hash}` and waits for the Gateway's Andamioscan-sync cycle — minutes on preprod. To just confirm the tx is on-chain (e.g. before building a follow-up that spends the same state UTxO), poll Blockfrost `/txs/{hash}` instead — returns 200 in ~15s.
- **Task `lovelace_amount` floor is 2 ADA.** `tasks_to_add` entries must carry `lovelace_amount ≥ 2_000_000` — this is the Cardano min-UTxO requirement for the task's datum-carrying output, not a reward or deposit. If you want a "no-reward" task, still set it to 2 ADA; the 2 ADA is recovered when the task is later removed or completed. Sending 0 returns `BUILD 400 "At least 2000000 lovelace required."`
- **Stake-script registration txs need the Mesh fallback signer.** `project_create` registers a stake script as part of minting the project — the tx carries a stake credential whose certificate witness is a *native script*, not a plain vkey. That native script encodes a multisig-style "all/any of these keys must sign" rule, so the node needs the witness set to express signatures against the script's required-signers list rather than just a free-floating vkey witness. Pycardano's `VerificationKeyWitness` path appends a single vkey witness but doesn't emit it in a way the script-hash accounting accepts, so the validator rejects at submit with a bare `error` (no Plutus trace). MeshJS's `signTx` goes through CSL's full CIP-30 flow and produces a witness set the node accepts. Adopt the Mesh signer **case-by-case** as we discover which endpoints involve script witnesses (stake registration, multi-party certificates, required-signers lists); don't pre-emptively switch every tx over — pycardano is faster, has no npm dependency, and works fine for vkey-only signing. See "Signing backends" below.
- **Sequential txs on the same course state UTxO must wait for chain confirmation.** `modules/manage` consumes the course state UTxO; submitting a second manage tx before the first is on-chain will either be rejected or build against a stale state. Between manage txs, poll Blockfrost until the first lands.

## The five-step flow

```
1. BUILD    POST  <andamio_url>/v2/tx/.../...           → {"unsigned_tx": "<cbor hex>"}
2. SIGN     attach VerificationKeyWitness from wallet payment skey
3. SUBMIT   POST  <blockfrost_url>/tx/submit (cbor)     → "<tx_hash>"
4. REGISTER POST  <andamio_url>/v2/tx/register          → Gateway starts polling Andamioscan
5. TRACK    poll  <andamio_url>/v2/tx/status/<tx_hash>  until updated / failed / expired
```

The Gateway description (from the spec) explicitly documents this sequence — steps 1–4 are **required**, step 5 is recommended.

## Files

- `scripts/andamio_tx.py` — reusable library. Everything lives here: config loading, spec refresh, wallet loading, and the five step functions + `run_flow()` convenience wrapper.
- `scripts/mint_access_token.py` — thin CLI for `POST /v2/tx/global/user/access-token/mint` (`tx_type=access_token_mint`). **Template for every future transaction type.**
- `scripts/track_tx.py` — standalone tracker CLI. Poll Gateway status for any tx_hash until it reaches `updated`/`failed`/`expired`, or `--once` for a single status check.
- `scripts/identities.py` — persistent identity store for the project's wallets. Maps wallet name → `{alias, address, access_token: {tx_hash, policy_id, minted_at}}` at `wallets/identities.json`. Future transaction types that need to reference a wallet's alias, policy id, or mint tx should read/write through here instead of asking the user to remember. Run `python3 scripts/identities.py` to print the current store.
- `scripts/instances.py` — persistent store for on-chain instances (courses, projects) keyed by instance id. `wallets/courses.json` records `{alias (owner), owner_wallet, teachers, tx_hash, created_at, label?}`. Extend with `record_project()` when the project flow is added.
- `scripts/create_course.py` — CLI for `/v2/tx/instance/owner/course/create` (`tx_type=course_create`). Demonstrates the "resolve signer alias via `identities.get_alias`" pattern every new tx should copy.
- `scripts/manage_modules.py` — CLI for `/v2/tx/course/teacher/modules/manage` (`tx_type=modules_manage`). Takes a JSON payload file with any of `modules_to_add` / `modules_to_remove` / `modules_to_update`. Remember to refetch `student_state_id` and include it on every update.
- `scripts/commit_assignment.py` — CLI for `/v2/tx/course/student/assignment/commit` (`tx_type=assignment_submit`). The student self-enrolls on first commit — no separate enroll tx needed. Records the commitment in `commitments.py`.
- `scripts/assess_assignments.py` — CLI for `/v2/tx/course/teacher/assignments/assess` (`tx_type=assessment_assess`). Batches `{alias, outcome}` decisions per student. **The payload does NOT carry `slt_hash`** — the chain pairs each decision with the student's pending commitment UTxO under this course. After submit, mirrors the outcome into `commitments.py` (`submitted → accepted|refused`).
- `scripts/claim_credentials.py` — CLI for `/v2/tx/course/student/credential/claim` (`tx_type=credential_claim`). One tx mints credentials for every `accepted` module AND exits the course (scenario 4). Payload has no slt list; chain uses all the student's accepted commitments. Mirrors local state: `accepted → claimed` (with `claim_tx`), any still-active `submitted → left`.
- `scripts/commitments.py` — persistent store at `wallets/commitments.json`, nested `{student_wallet → course_id → slt_hash → {tx_hash, assignment_info, status}}`. `status` starts as `submitted` and flips to `accepted`/`refused` via `update_status()` when a later assessment tx resolves it.
- `scripts/commit_task.py` — CLI for `/v2/tx/project/contributor/task/commit` (`tx_type=task_submit`). Project analog of `commit_assignment.py`. Auto-fetches `contributor_state_id`. **Defaults to `--signer mesh`** — first-time commit self-enrolls the contributor and registers a stake script on their contributor-state UTxO.
- `scripts/claim_project_credentials.py` — CLI for `/v2/tx/project/contributor/credential/claim` (`tx_type=project_credential_claim`). Project analog of `claim_credentials.py` but with a key divergence: **claim REQUIRES no active commitment**. If the contributor has a pending task commitment, BUILD returns `422 STATE_ERROR: "Contributor is committed."` So leaving-by-claiming on projects is two txs: `task_action.py --leave` first, then claim. Mints credential tokens for every task in `accepted` status; payload carries no task_hash list. Defaults to `--signer mesh` (spends contributor-state UTxO).
- `scripts/assess_tasks.py` — CLI for `/v2/tx/project/manager/tasks/assess` (`tx_type=task_assess`). Project analog of `assess_assignments.py`. Batches `task_decisions: [{alias, outcome}]` where outcome is `accept | refuse | deny` (note the extra `deny` compared to the assignment `accept|refuse`). Auto-fetches `contributor_state_id`. Pycardano signer works — assess spends the contributor-state UTxO but doesn't register a new stake script.
- `scripts/task_action.py` — CLI for `/v2/tx/project/contributor/task/action` (`tx_type=task_submit`). Two modes, dispatched by **PRESENCE** of the `project_info` field in the request body (the API has no explicit action discriminator):
  - `--info "<text>"` (≤140 chars) — UPDATE-INFO. Field present. Spends the active task commitment UTxO and rebuilds it with the new info string. Commitment STAYS active; slot is NOT released. The Andamio indexer tags it as a `UserBob REFUSED` row in the project's `assessments[]`, but that's API-side bookkeeping; on-chain the commitment is still active.
  - `--leave` — LEAVE / RELEASE. Field OMITTED entirely (passing empty string is the update-to-empty path, NOT leave). Releases the commitment slot so the contributor can commit to a different task. Indexer tags as `UserBob ACCEPTED` self-assessment with no new submission row.

  Confirmed empirically (Apr 2026): leave with empty `project_info` was followed by `task/commit` returning `422 STATE_ERROR`; leave with `project_info` omitted was followed by a successful `task/commit` to a different task. **`--info ""` is NOT a leave — the CLI enforces this.** The chain targets whichever pending commitment exists under the signer (one active per contributor per project) — no `task_hash` in payload. Defaults to `--signer mesh` (spends the contributor-state UTxO whose stake script was registered at first commit).
- `scripts/manage_tasks.py` — CLI for `/v2/tx/project/manager/tasks/manage` (`tx_type=tasks_manage`). Project analog of `manage_modules`. Auto-fetches `contributor_state_id` from `/v2/project/user/project/{id}` unless overridden. `expiration_posix` is MILLISECONDS. Each added task needs `lovelace_amount ≥ 2_000_000` (min-UTxO, not a reward).
- `scripts/fund_treasury.py` — CLI for `/v2/tx/project/user/treasury/add-funds` (`tx_type=treasury_fund`). Anyone with an alias can fund (signer doesn't need to be owner/manager). Takes `--ada` for plain ADA or repeatable `--asset <class>:<qty>` for tokens. Pycardano signer works — this tx doesn't register a stake script.
- `scripts/create_project.py` — CLI for `/v2/tx/instance/owner/project/create` (`tx_type=project_create`). **Defaults to `--signer mesh`** because pycardano's witness layout is rejected by the project validator (see "Signing backends"). Persists to `wallets/projects.json` via `instances.record_project`.
- `scripts/dry_run_project_create.py` — BUILD + SIGN only, no SUBMIT. Dumps signed CBOR hex to a file for inspection. Supports `--signer mesh|pycardano` to diff witness layouts.
- `scripts/mesh-signer/` — standalone Node/TS helper that signs an unsigned tx with MeshJS. Self-contained `package.json` (pinned `@meshsdk/core@1.9.0-beta.102`, `tsx`). Reads a cardano-cli-format `*.payment.skey` file directly (no BIP32 root needed). Invoked via `npx tsx sign.ts` — see "Signing backends".

## Signing backends

Two signers are available; most flows use pycardano, specific ones use Mesh.

**Default: pycardano** (`andamio_tx.sign_tx`). Imported, fast, no subprocess. Works for `access_token_mint`, `course_create`, `modules_manage`, assignment commit/assess, credential claim.

**Fallback: MeshJS** (`scripts/mesh-signer/sign.ts`, invoked via `npx tsx`). Required when the tx includes script witnesses the node expects to see via CIP-30-style signing semantics (stake script registration, native-script certificates, required-signers lists). Known cases:
- `project_create` — the tx registers a stake script whose certificate witness is a native script (multisig rule). Pycardano's single-vkey witness layout is rejected at submit with a bare `error` (no Plutus trace); the same unsigned tx signed by Mesh is accepted. Witness set is ~9 bytes larger because Mesh emits the witness entries in the layout the node's script-accounting expects.
- `task_submit` (first-time contributor only) — a contributor's first `/task/commit` self-enrolls them on the project, which mints the contributor state and registers a stake script on the contributor-state UTxO. Same root cause as `project_create`: pycardano submit → `PlutusV3 script failed`; mesh submit → accepted. For subsequent task commits (after the contributor-state UTxO already exists), pycardano *may* work — not yet verified; current default is mesh for safety.

The rule of thumb: if the BUILD response is fine but submit is rejected with no useful error, check whether the unsigned tx carries a `certificates` field or a `required_signers` list — that's the signal to switch to mesh.

**How to wire it into a new CLI:** copy the `_sign_with_mesh` helper from `scripts/create_project.py`. It shells out to `mesh-signer/` with `--unsigned-hex` and `--skey-file`, returns signed CBOR bytes. Expose it as `--signer mesh` on the CLI and default per-endpoint based on whether we've confirmed pycardano works for that endpoint's validator.

**Don't switch every endpoint over.** Pycardano is faster and has no npm dependency. Only flip an endpoint to mesh after we've observed pycardano fail at submit (not at BUILD — that's almost always a payload issue).

**First-time setup:** `cd scripts/mesh-signer && npm install`. The `node_modules/` is gitignored-worthy but the pinned `package-lock.json` is what keeps the signer reproducible.

## Visibility while scripts run

Every flow writes a timestamped line log to `./logs/tx-YYYYmmdd-HHMMSS-<label>.log`. The script prints the log path as its first line, so from another terminal you can always follow progress live:

```bash
tail -f logs/tx-*.log
```

This matters because when the assistant runs a long-running command, stderr is buffered until the tool call completes — the log file is what lets you see what's happening in real time. Prefer this workflow:

1. Assistant runs `mint_access_token.py` (fast, no tracking) — completes in ~3 s.
2. Assistant (or you) runs `track_tx.py <hash>` separately when the indexer is caught up.

## Prerequisites

- `.env` at project root with `ANDAMIO_API_KEY`, `ANDAMIO_API_URL`, `BLOCKFROST_PROJECT_ID`, `BLOCKFROST_URL` (already populated in this repo).
- Wallet keys in `./wallets/<name>.payment.skey` + `./wallets/<name>.addr` (generate with the `generate-cardano-wallet` skill).
- `pycardano` + `requests` installed (already installed in this repo).
- `reference/andamio-openapi.json` — cached copy of the live spec. The library auto-refreshes if missing or > 1 hour old.

## Running an existing transaction type — mint access token

```bash
# Fast path: build + sign + submit + register, exit. (~3 seconds)
python3 .claude/skills/andamio-transaction/scripts/mint_access_token.py \
    --wallet admin --alias AdminAlice

# Same, but also block until the Gateway state hits updated/failed/expired.
python3 .claude/skills/andamio-transaction/scripts/mint_access_token.py \
    --wallet user --alias UserBob --track
```

stderr shows step-by-step progress; stdout is a JSON result with `tx_hash`, `register`, `log_file`, and `final_status` (if `--track` was on). The full trace is always in the log file regardless of stderr buffering.

## Tracking an already-submitted tx

```bash
# Poll until done (max 15min by default)
python3 .claude/skills/andamio-transaction/scripts/track_tx.py <tx_hash>

# Just check the current state once
python3 .claude/skills/andamio-transaction/scripts/track_tx.py <tx_hash> --once
```

## Adding support for a new transaction type

Every `/v2/tx/...` endpoint in the Andamio API follows the same build/sign/submit/register pattern. To support a new one, copy `mint_access_token.py` and change three things:

1. **`ENDPOINT`** — the `/v2/tx/...` path (look it up in `reference/andamio-openapi.json`).
2. **`TX_TYPE`** — the value from the `RegisterPendingTxRequest.tx_type` enum that matches. Valid values (from the spec):
   `course_create, course_enroll, modules_manage, teachers_update, managers_manage, assignment_submit, assessment_assess, credential_claim, project_create, project_join, tasks_manage, task_submit, task_assess, project_credential_claim, blacklist_update, treasury_fund, access_token_mint`.
3. **Payload** — read the endpoint's request schema in the OpenAPI spec, build the dict, and pass it to `run_flow()`. If the tx affects a specific course or project, also pass `instance_id=<course_id or project_id>`.

Example shape:

```python
from andamio_tx import Wallet, run_flow

wallet = Wallet.load("admin")
result = run_flow(
    endpoint="/v2/tx/course/student/assignment/commit",
    payload={"course_id": "...", "course_module_code": "...", "initiator_data": wallet.address, ...},
    tx_type="assignment_submit",
    signer=wallet,
    instance_id="<course_id>",
)
```

Consult `reference/andamio-openapi.json` for the exact payload shape of the endpoint you're targeting. If the spec is stale, call `andamio_tx.refresh_spec()` or just delete the local cache.

## Key design notes

- **Signing uses a VerificationKeyWitness appended to the existing witness set** — the unsigned tx from Andamio may already have script witnesses, so we never replace, only append. Idempotent: re-signing with the same wallet is a no-op.
- **Blockfrost expects raw CBOR bytes**, `Content-Type: application/cbor`, and `project_id` header. It returns the tx_hash as a bare JSON string.
- **Track polling waits 25s before the first poll** (block time) and then polls every 12s, matching the spec's "Recommended Polling" guidance.
- **The TX state machine in Andamio** goes `pending → confirmed → updated` on success, or `failed / expired` on failure. `updated` means the off-chain database has caught up — that's the real "done" signal, not `confirmed`.

## What to do when things fail

- `BUILD failed 400` — check the payload against the endpoint's schema in `reference/andamio-openapi.json`. Most often `initiator_data` is missing or the alias is too long (>31 chars).
- `SUBMIT failed` — the signed tx was rejected by the node. Common causes: insufficient funds (need ~2 ADA + collateral), the wallet already minted this token, or the unsigned tx is stale (>2h old). Rebuild from step 1.
- `TRACK` times out or returns `expired` — the tx was submitted but never confirmed. Check `wallets/` balance to see if it ever landed on-chain.
