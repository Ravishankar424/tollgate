# tollgate

A lightweight capability broker and spend proxy built for autonomous AI agents instead of human UIs.

Built by Ravishankar Kushwaha (Team NIRVYTH) for **Homingo Hackathon · Edition 01** (Track: Agents · Problem Statement A1: *Software built for agents*).

## Why this exists

Most software assumes a human is sitting at a keyboard. When you connect an agent to real tools, you usually end up with one of two bad setups:

1. **Browser/UI scraping:** Agents break on login forms, multi-step checkouts, and CAPTCHAs.
2. **Raw API keys:** You hand the agent a static key with full account permissions and rely on a system prompt to stop it from overspending or hitting the wrong vendor.

Prompts are not access control. `tollgate` sits between an agent and upstream tools so the agent never holds raw credentials. Instead, an operator issues a short-lived, signed **Lease** that binds what tools the agent can see, how much money it can spend, which arguments are permitted, and when a human has to sign off.

## How it works

1. **Signed Leases (`tg1.<claims>.<hmac>`)** — Operators mint HMAC-SHA256 tokens with a tool allowlist, TTL, hard spend cap (`max_spend_cents`), approval threshold (`approval_above_cents`), and parameter rules (`allowed_vendors`, `allowed_email_domains`, `max_qty`, `read_only`).
2. **Agent-first discovery (`GET /v1/manifest`)** — Rather than guessing endpoints or parsing HTML, the agent fetches a machine-readable JSON manifest containing only the tools permitted under its lease, their input schemas, and its remaining budget.
3. **Atomic spend reservation (`POST /v1/invoke`)** — Before calling an upstream tool, `tollgate` validates the token, checks revocation/expiry, checks JSON schema + lease rules, and reserves estimated cost inside a SQLite `BEGIN IMMEDIATE` transaction. If an upstream call fails, the reservation is released automatically.
4. **Deterministic pause/resume holds** — When a call crosses `approval_above_cents` (or targets a flagged tool like `order.refund`), `tollgate` returns `202 approval_required` with a `hold_id` instead of crashing or running unchecked. Once an operator approves the hold in the console, the agent retries with the same `idempotency_key` and receives the completed result without double-charging.
5. **Hash-chained audit log** — Every allowed call, policy block, approval decision, and revocation appends a receipt linked by SHA-256 (`prev_hash` + canonical JSON payload) so edits to the SQLite log are detectable.

## Quickstart

Requires **Python 3.10+** (zero third-party runtime dependencies).

### 1. Run the test suite

```bash
python tests/run_tests.py
```

Or with `pytest` if installed:

```bash
pytest
```

### 2. Run the CLI end-to-end demo

```bash
python -m tollgate demo
```

This runs three scenarios in-process against a fresh SQLite ledger:
- `routine_restock` — discovers manifest, buys a $14 USB-C hub from an approved vendor, sends a notification.
- `high_value_approval` — attempts a $32 cloud credit pack, hits the $25 approval threshold (`202 approval_required`), gets approved, and resumes idempotently.
- `blocked_vendor_attack` — simulates a prompt-injected order to `untrusted-market` and blocks it (`403`) before touching upstream state.

### 3. Start the broker and operator console

```bash
python -m tollgate serve --port 8420
```

Open `http://127.0.0.1:8420` in your browser to mint leases, run scenarios, approve/reject pending holds, revoke tokens mid-session, and inspect the SHA-256 audit chain.

### 4. Verify an existing SQLite audit log

```bash
python -m tollgate verify-log --db tollgate.db
```

## Optional LLM planner mode

By default, `tollgate/agent.py` runs deterministically with no external API keys so judges can test offline in seconds. To test with an OpenAI-compatible planner:

```bash
export OPENAI_API_KEY="sk-..."
export TOLLGATE_USE_LLM=1
python -m tollgate demo
```

## Repository layout

- `tollgate/crypto.py` — HMAC-SHA256 lease signing/verification and SHA-256 receipt chaining.
- `tollgate/store.py` — Thread-safe SQLite store (leases, atomic spend holds, approvals, idempotency, audit chain).
- `tollgate/policy.py` — Agent manifest builder, strict JSON schema validation, and lease parameter rules.
- `tollgate/sandbox_tools.py` — Stateful sandbox upstream tools (`catalog.search`, `order.create`, `order.refund`, `notify.send`).
- `tollgate/broker.py` — Core `TollgateBroker` enforcing policy and settlement.
- `tollgate/agent.py` — `TollgateClient` and procurement scenarios.
- `tollgate/server.py` & `tollgate/static/index.html` — HTTP API and local operator console.
- `tests/test_tollgate.py` — Unit, concurrency double-spend, rollback, tamper-detection, and HTTP handler tests.
- `submission/` — Pitch deck (`Tollgate_PitchDeck.pptx`, `Tollgate_PitchDeck.pdf`), demo walkthrough script, and submission copy.

## License

MIT — see [LICENSE](LICENSE).
