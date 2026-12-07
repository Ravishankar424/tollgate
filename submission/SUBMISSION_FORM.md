# Homingo Hackathon Edition 01 — Final Submission Pack

Use the exact values below on your Homingo dashboard (`https://hackathon.homingo.co.in/me`).

---

## 1. Project name *

```
tollgate
```

---

## 2. Summary * (1,865 / 2,000 characters)

Copy and paste the text below verbatim:

```
Most software assumes a human is holding the keyboard. When you connect an AI agent to real tools, you usually end up with one of two bad setups: scraping human web UIs (which breaks on logins and checkout forms) or handing the agent a static API key with full permissions and hoping a system prompt keeps it from overspending.

I built tollgate for Problem Statement A1 (Software built for agents): a self-hosted capability broker and spend proxy that lets agents act as first-class software callers under hard, enforceable boundaries.

Instead of raw credentials, an operator mints a short-lived HMAC-SHA256 Lease binding allowed tools, TTL, a dollar spend cap, an approval threshold, and parameter rules (vendor allowlists, email domains, max quantity).

How it works:
1. Machine-readable discovery: An agent calls GET /v1/manifest with its lease token and receives only the tools it may call, strict JSON input schemas, and its remaining budget.
2. Atomic spend reservation: On POST /v1/invoke, tollgate verifies the signature, revocation status, schema, and lease rules, then reserves the estimated cost inside a SQLite BEGIN IMMEDIATE transaction before running the upstream tool. Failed calls release the hold automatically.
3. Pause and resume on human holds: Calls crossing the approval threshold (or sensitive tools like refunds) return 202 approval_required with a hold ID. Once approved in the local web console, the agent retries with the same idempotency key and completes without double-charging.
4. Tamper-evident receipts: Every allow, block, approval, and revocation is linked into a SHA-256 hash chain verifiable via CLI.

Built in zero-dependency Python 3.10+ with an interactive operator console, a stateful sandbox vendor backend, an autonomous procurement agent, and 8 automated tests covering concurrent double-spend races and log tampering.
```

---

## 3. Public GitHub repository *

1. Create a **public** repository named `tollgate` on your GitHub account (`https://github.com/Ravishankar424`).
2. Push the project from `C:\Users\rs681\.gemini\antigravity\scratch\tollgate`:

```powershell
cd C:\Users\rs681\.gemini\antigravity\scratch\tollgate
git init
git add .
git commit -m "Initial commit: tollgate capability broker and spend proxy for agents"
git branch -M main
git remote add origin https://github.com/Ravishankar424/tollgate.git
git push -u origin main
```

3. Paste into the form:
`https://github.com/Ravishankar424/tollgate`

---

## 4. Demo video link *

- Follow [DEMO_VIDEO_SCRIPT.md](DEMO_VIDEO_SCRIPT.md) (~90 seconds).
- Upload to YouTube (Unlisted), Loom, or Google Drive (Anyone with the link can view).

---

## 5. Pitch deck link *

- Upload `submission/Tollgate_PitchDeck.pdf` (or `submission/Tollgate_PitchDeck.pptx`) to Google Drive and enable **Anyone with the link -> Viewer**.

---

## 6. Live website link (optional)

- Leave blank (judges can run locally in one command: `python -m tollgate serve`), or deploy on Render/Railway with start command `python -m tollgate serve --host 0.0.0.0 --port $PORT`.

---

## 7. Optional Partner Perks Checklist

- **Keploy Badge Eligibility:** Star `https://github.com/keploy/keploy` on GitHub and click "Verify with GitHub" on your Homingo dashboard before 11:59 PM IST.

---

## 8. LinkedIn Showcase Post (After Submitting)

```
Built tollgate for #HomingoHackDays (Edition 01 — Agents track, A1: Software built for agents).

When you wire an AI agent to real tools, handing over a raw API key and hoping the prompt prevents overspending isn't real security.

tollgate puts a small capability proxy in front of upstream tools:
- Agents discover permitted tools and remaining budget via GET /v1/manifest
- Operators mint signed, TTL-bound Leases with hard spend caps and vendor allowlists
- Budget reservations happen atomically in SQLite before execution
- High-value calls pause cleanly with a hold_id and resume idempotently once approved
- Every call writes a SHA-256 hash-chained receipt

Zero external dependencies (Python 3.10+ + SQLite), includes a local operator console and test suite.

Repo: https://github.com/Ravishankar424/tollgate

Tagging @Homingo — feedback welcome!
```
