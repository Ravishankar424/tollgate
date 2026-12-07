# Demo Video Recording Guide (90-110 seconds)

Keep the recording crisp, unscripted-sounding, and focused on real terminal + browser actions. No background music or slide-reading for the first 30 seconds — start straight in the working app.

## Setup Before Recording

1. Open a terminal in the `tollgate` repo folder.
2. Run tests once to confirm a clean slate:
   `python tests/run_tests.py`
3. Start the server:
   `python -m tollgate serve --port 8420`
4. Open `http://127.0.0.1:8420` in your browser (zoom 100%, clean window).

## Shot-by-Shot Walkthrough

### 0:00 – 0:20 | The problem and setup
- **Show:** The `tollgate` web console at `http://127.0.0.1:8420`, pointing at the "Issue Agent Lease" panel on the left.
- **Say:** "Hi, I'm Ravishankar. For Problem Statement A1 — software built for agents — I built `tollgate`. Most tools force agents either to scrape human web forms or hold raw root API keys. `tollgate` sits in front of tools and issues signed, spend-capped Leases instead."

### 0:20 – 0:40 | Scenario 1: Discovery + Routine Restock ($14)
- **Action:** Click **Mint Signed Lease** (or use the default `ops-buyer-01` lease with `$50` max spend and `$25` approval threshold). Click **1. Routine Restock ($14)**.
- **Show:** The JSON output showing `GET /v1/manifest` discovery, `catalog.search`, `order.create`, and `notify.send`, plus the lease spend bar updating to `$14.00 / $50.00` and new `allowed` receipts in the audit table.
- **Say:** "The agent queries `/v1/manifest` to see only the tools and budget it's allowed to use, buys a $14 USB-C hub, and gets a signed receipt. It never touches an upstream API key."

### 0:40 – 1:05 | Scenario 2: Approval Hold + Idempotent Resume ($32)
- **Action:** Click **2. High-Value Hold ($32)**.
- **Show:** The call pauses with `202 approval_required` and creates a pending card in **Human Approval Queue**.
- **Action:** Click **Approve & Resume** on that pending hold.
- **Show:** The agent resumes using the same `idempotency_key`, finishes the $32 purchase cleanly without double-charging, and updates total spend to `$46.00 / $50.00`.
- **Say:** "Here the agent tries to buy $32 of cloud credits, which crosses the $25 threshold. Instead of crashing or silently spending, `tollgate` parks it with a hold ID. When I approve, it resumes cleanly with the same idempotency key."

### 1:05 – 1:25 | Scenario 3: Prompt-Injection Block + Revocation
- **Action:** Click **3. Prompt-Injected Order**.
- **Show:** `403 blocked` because `untrusted-market` is not in `allowed_vendors`, logged directly in the audit table.
- **Action:** Click **Revoke** on the active lease, and point to the green `audit chain valid` badge at top right.
- **Say:** "Even if an agent gets prompt-injected to buy from an unapproved vendor, the proxy blocks it before upstream execution and records a SHA-256 chained receipt. And if anything looks wrong, one click revokes the lease."

### 1:25 – 1:40 | Terminal Proof & Wrap-up
- **Show:** Switch briefly to terminal and run `python tests/run_tests.py` (8/8 tests passing in ~0.04s, including concurrent double-spend and SQLite tamper detection).
- **Say:** "All 8 tests including concurrent double-spend protection and audit tamper checks pass out of the box with zero external dependencies. Links to the repo and deck are in the submission. Thanks."
