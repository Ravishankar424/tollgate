"""SQLite persistence for leases, atomic budget holds, approvals, and chained receipts."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .crypto import compute_receipt_hash, new_id, sha256_hex

GENESIS_HASH = "0" * 64


class TollgateStore:
    """Thread-safe SQLite store with atomic spend reservation and tamper-evident audit log."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA foreign_keys=ON;

                CREATE TABLE IF NOT EXISTS leases (
                    lease_id TEXT PRIMARY KEY,
                    agent_name TEXT NOT NULL,
                    purpose TEXT NOT NULL,
                    allowed_tools TEXT NOT NULL,
                    max_spend_cents INTEGER NOT NULL,
                    spent_cents INTEGER NOT NULL DEFAULT 0,
                    reserved_cents INTEGER NOT NULL DEFAULT 0,
                    approval_above_cents INTEGER NOT NULL,
                    rules_json TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0,
                    token TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS approvals (
                    hold_id TEXT PRIMARY KEY,
                    lease_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    args_json TEXT NOT NULL,
                    args_hash TEXT NOT NULL,
                    estimated_cents INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    idempotency_key TEXT,
                    status TEXT NOT NULL, -- pending | approved | rejected | consumed
                    decided_by TEXT,
                    decision_note TEXT,
                    created_at INTEGER NOT NULL,
                    decided_at INTEGER
                );

                CREATE TABLE IF NOT EXISTS idempotency (
                    lease_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    request_hash TEXT NOT NULL,
                    status_code INTEGER NOT NULL,
                    response_json TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    PRIMARY KEY (lease_id, idempotency_key)
                );

                CREATE TABLE IF NOT EXISTS audit_log (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    receipt_id TEXT NOT NULL UNIQUE,
                    lease_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    outcome TEXT NOT NULL, -- allowed | blocked | approval_required | approved | rejected | failed | revoked
                    cost_cents INTEGER NOT NULL DEFAULT 0,
                    args_hash TEXT NOT NULL,
                    detail_json TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    entry_hash TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );
                """
            )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def create_lease(
        self,
        lease_id: str,
        agent_name: str,
        purpose: str,
        allowed_tools: List[str],
        max_spend_cents: int,
        approval_above_cents: int,
        rules: Dict[str, Any],
        created_at: int,
        expires_at: int,
        token: str,
    ) -> Dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO leases (
                    lease_id, agent_name, purpose, allowed_tools, max_spend_cents,
                    spent_cents, reserved_cents, approval_above_cents, rules_json,
                    created_at, expires_at, revoked, token
                ) VALUES (?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?, 0, ?)
                """,
                (
                    lease_id,
                    agent_name,
                    purpose,
                    json.dumps(allowed_tools),
                    max_spend_cents,
                    approval_above_cents,
                    json.dumps(rules),
                    created_at,
                    expires_at,
                    token,
                ),
            )
            return self.get_lease(lease_id)  # type: ignore[return-value]

    def get_lease(self, lease_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM leases WHERE lease_id = ?", (lease_id,)).fetchone()
            return self._row_to_lease(row) if row else None

    def list_leases(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM leases ORDER BY created_at DESC").fetchall()
            return [self._row_to_lease(r) for r in rows]

    def revoke_lease(self, lease_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            self._conn.execute("UPDATE leases SET revoked = 1 WHERE lease_id = ?", (lease_id,))
            lease = self.get_lease(lease_id)
            if lease:
                self.append_audit(
                    lease_id=lease_id,
                    tool_name="lease.revoke",
                    outcome="revoked",
                    cost_cents=0,
                    args_hash=sha256_hex(lease_id),
                    detail={"reason": "revoked by operator"},
                )
            return lease

    def reserve_budget(self, lease_id: str, amount_cents: int) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """Atomically check remaining budget and reserve amount_cents before calling upstream."""
        if amount_cents < 0:
            return False, "invalid_amount", None
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                row = self._conn.execute("SELECT * FROM leases WHERE lease_id = ?", (lease_id,)).fetchone()
                if not row:
                    self._conn.execute("ROLLBACK")
                    return False, "lease_not_found", None
                remaining = row["max_spend_cents"] - row["spent_cents"] - row["reserved_cents"]
                if amount_cents > remaining:
                    self._conn.execute("ROLLBACK")
                    return False, "budget_exceeded", self._row_to_lease(row)
                self._conn.execute(
                    "UPDATE leases SET reserved_cents = reserved_cents + ? WHERE lease_id = ?",
                    (amount_cents, lease_id),
                )
                updated = self._conn.execute("SELECT * FROM leases WHERE lease_id = ?", (lease_id,)).fetchone()
                self._conn.execute("COMMIT")
                return True, "", self._row_to_lease(updated)
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def settle_budget(self, lease_id: str, reserved_cents: int, actual_cents: int) -> None:
        """Convert reserved funds into final spent_cents (refunding any unused portion)."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute(
                    """
                    UPDATE leases
                    SET reserved_cents = MAX(0, reserved_cents - ?),
                        spent_cents = spent_cents + ?
                    WHERE lease_id = ?
                    """,
                    (reserved_cents, actual_cents, lease_id),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def release_reservation(self, lease_id: str, reserved_cents: int) -> None:
        """Release reserved funds if upstream call failed before charging."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute(
                    "UPDATE leases SET reserved_cents = MAX(0, reserved_cents - ?) WHERE lease_id = ?",
                    (reserved_cents, lease_id),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def get_idempotent(self, lease_id: str, key: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM idempotency WHERE lease_id = ? AND idempotency_key = ?",
                (lease_id, key),
            ).fetchone()
            if not row:
                return None
            return {
                "request_hash": row["request_hash"],
                "status_code": row["status_code"],
                "response": json.loads(row["response_json"]),
            }

    def save_idempotent(
        self,
        lease_id: str,
        key: str,
        request_hash: str,
        status_code: int,
        response: Dict[str, Any],
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO idempotency
                (lease_id, idempotency_key, request_hash, status_code, response_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (lease_id, key, request_hash, status_code, json.dumps(response), int(time.time())),
            )

    def create_approval(
        self,
        lease_id: str,
        tool_name: str,
        args: Dict[str, Any],
        args_hash: str,
        estimated_cents: int,
        reason: str,
        idempotency_key: Optional[str],
    ) -> Dict[str, Any]:
        with self._lock:
            if idempotency_key:
                existing = self._conn.execute(
                    "SELECT * FROM approvals WHERE lease_id = ? AND idempotency_key = ? ORDER BY created_at DESC LIMIT 1",
                    (lease_id, idempotency_key),
                ).fetchone()
                if existing:
                    return self._row_to_approval(existing)
            hold_id = new_id("hld")
            now = int(time.time())
            self._conn.execute(
                """
                INSERT INTO approvals (
                    hold_id, lease_id, tool_name, args_json, args_hash, estimated_cents,
                    reason, idempotency_key, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    hold_id,
                    lease_id,
                    tool_name,
                    json.dumps(args),
                    args_hash,
                    estimated_cents,
                    reason,
                    idempotency_key,
                    now,
                ),
            )
            return self.get_approval(hold_id)  # type: ignore[return-value]

    def get_approval(self, hold_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM approvals WHERE hold_id = ?", (hold_id,)).fetchone()
            return self._row_to_approval(row) if row else None

    def find_approval_for_call(self, lease_id: str, tool_name: str, args_hash: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM approvals
                WHERE lease_id = ? AND tool_name = ? AND args_hash = ? AND status IN ('approved', 'rejected', 'pending')
                ORDER BY created_at DESC LIMIT 1
                """,
                (lease_id, tool_name, args_hash),
            ).fetchone()
            return self._row_to_approval(row) if row else None

    def decide_approval(self, hold_id: str, approve: bool, decided_by: str, note: str = "") -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM approvals WHERE hold_id = ?", (hold_id,)).fetchone()
            if not row or row["status"] != "pending":
                return self._row_to_approval(row) if row else None
            new_status = "approved" if approve else "rejected"
            now = int(time.time())
            self._conn.execute(
                """
                UPDATE approvals SET status = ?, decided_by = ?, decision_note = ?, decided_at = ?
                WHERE hold_id = ?
                """,
                (new_status, decided_by, note, now, hold_id),
            )
            updated = self.get_approval(hold_id)
            if updated:
                self.append_audit(
                    lease_id=updated["lease_id"],
                    tool_name=updated["tool_name"],
                    outcome=new_status,
                    cost_cents=0,
                    args_hash=updated["args_hash"],
                    detail={"hold_id": hold_id, "decided_by": decided_by, "note": note},
                )
            return updated

    def mark_approval_consumed(self, hold_id: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE approvals SET status = 'consumed' WHERE hold_id = ?", (hold_id,))

    def list_approvals(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            if status:
                rows = self._conn.execute(
                    "SELECT * FROM approvals WHERE status = ? ORDER BY created_at DESC", (status,)
                ).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM approvals ORDER BY created_at DESC").fetchall()
            return [self._row_to_approval(r) for r in rows]

    def append_audit(
        self,
        lease_id: str,
        tool_name: str,
        outcome: str,
        cost_cents: int,
        args_hash: str,
        detail: Dict[str, Any],
    ) -> Dict[str, Any]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                last = self._conn.execute(
                    "SELECT entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1"
                ).fetchone()
                prev_hash = last["entry_hash"] if last else GENESIS_HASH
                receipt_id = new_id("rcpt")
                created_at = int(time.time())
                body = {
                    "receipt_id": receipt_id,
                    "lease_id": lease_id,
                    "tool_name": tool_name,
                    "outcome": outcome,
                    "cost_cents": cost_cents,
                    "args_hash": args_hash,
                    "detail": detail,
                    "created_at": created_at,
                }
                entry_hash = compute_receipt_hash(prev_hash, body)
                self._conn.execute(
                    """
                    INSERT INTO audit_log (
                        receipt_id, lease_id, tool_name, outcome, cost_cents,
                        args_hash, detail_json, prev_hash, entry_hash, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        receipt_id,
                        lease_id,
                        tool_name,
                        outcome,
                        cost_cents,
                        args_hash,
                        json.dumps(detail),
                        prev_hash,
                        entry_hash,
                        created_at,
                    ),
                )
                row = self._conn.execute(
                    "SELECT * FROM audit_log WHERE receipt_id = ?", (receipt_id,)
                ).fetchone()
                self._conn.execute("COMMIT")
                return self._row_to_audit(row)
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def list_audit(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM audit_log ORDER BY seq DESC LIMIT ?", (limit,)
            ).fetchall()
            return [self._row_to_audit(r) for r in rows]

    def verify_audit_chain(self) -> Tuple[bool, int, Optional[str]]:
        """Recompute every SHA-256 link from genesis and report any tampering."""
        with self._lock:
            rows = self._conn.execute("SELECT * FROM audit_log ORDER BY seq ASC").fetchall()
            expected_prev = GENESIS_HASH
            for r in rows:
                if r["prev_hash"] != expected_prev:
                    return False, len(rows), f"broken prev_hash at seq={r['seq']} ({r['receipt_id']})"
                body = {
                    "receipt_id": r["receipt_id"],
                    "lease_id": r["lease_id"],
                    "tool_name": r["tool_name"],
                    "outcome": r["outcome"],
                    "cost_cents": r["cost_cents"],
                    "args_hash": r["args_hash"],
                    "detail": json.loads(r["detail_json"]),
                    "created_at": r["created_at"],
                }
                actual = compute_receipt_hash(expected_prev, body)
                if actual != r["entry_hash"]:
                    return False, len(rows), f"hash mismatch at seq={r['seq']} ({r['receipt_id']})"
                expected_prev = r["entry_hash"]
            return True, len(rows), None

    @staticmethod
    def _row_to_lease(row: sqlite3.Row) -> Dict[str, Any]:
        remaining = max(0, row["max_spend_cents"] - row["spent_cents"] - row["reserved_cents"])
        return {
            "lease_id": row["lease_id"],
            "agent_name": row["agent_name"],
            "purpose": row["purpose"],
            "allowed_tools": json.loads(row["allowed_tools"]),
            "max_spend_cents": row["max_spend_cents"],
            "spent_cents": row["spent_cents"],
            "reserved_cents": row["reserved_cents"],
            "remaining_cents": remaining,
            "approval_above_cents": row["approval_above_cents"],
            "rules": json.loads(row["rules_json"]),
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
            "revoked": bool(row["revoked"]),
            "token": row["token"],
        }

    @staticmethod
    def _row_to_approval(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "hold_id": row["hold_id"],
            "lease_id": row["lease_id"],
            "tool_name": row["tool_name"],
            "args": json.loads(row["args_json"]),
            "args_hash": row["args_hash"],
            "estimated_cents": row["estimated_cents"],
            "reason": row["reason"],
            "idempotency_key": row["idempotency_key"],
            "status": row["status"],
            "decided_by": row["decided_by"],
            "decision_note": row["decision_note"],
            "created_at": row["created_at"],
            "decided_at": row["decided_at"],
        }

    @staticmethod
    def _row_to_audit(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "seq": row["seq"],
            "receipt_id": row["receipt_id"],
            "lease_id": row["lease_id"],
            "tool_name": row["tool_name"],
            "outcome": row["outcome"],
            "cost_cents": row["cost_cents"],
            "args_hash": row["args_hash"],
            "detail": json.loads(row["detail_json"]),
            "prev_hash": row["prev_hash"],
            "entry_hash": row["entry_hash"],
            "created_at": row["created_at"],
        }
