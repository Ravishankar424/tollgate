"""Core capability broker: lease issuance, manifest discovery, policy gate, and receipts."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .crypto import canonical_json, new_id, sha256_hex, sign_lease_token, verify_lease_token
from .policy import ToolSpec, build_agent_manifest, check_lease_rules, validate_against_schema
from .sandbox_tools import SandboxUpstream
from .store import TollgateStore


class TollgateBroker:
    """Enforces signed agent leases in front of upstream tools."""

    def __init__(
        self,
        db_path: str | Path = ":memory:",
        signing_secret: Optional[str] = None,
        upstream: Optional[SandboxUpstream] = None,
    ) -> None:
        self.secret = signing_secret or os.environ.get("TOLLGATE_SECRET") or "tollgate-local-dev-secret"
        self.store = TollgateStore(db_path)
        self.upstream = upstream or SandboxUpstream()
        self.registry: Dict[str, ToolSpec] = self.upstream.build_registry()

    def close(self) -> None:
        self.store.close()

    def create_lease(
        self,
        agent_name: str,
        purpose: str,
        allowed_tools: Optional[List[str]] = None,
        max_spend_cents: int = 5000,
        approval_above_cents: int = 2500,
        ttl_seconds: int = 3600,
        rules: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        tools = allowed_tools or ["catalog.search", "order.create", "order.refund", "notify.send"]
        unknown = [t for t in tools if t not in self.registry]
        if unknown:
            raise ValueError(f"unknown tool(s): {', '.join(unknown)}")
        if max_spend_cents < 0 or approval_above_cents < 0:
            raise ValueError("spend limits must be non-negative")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")

        now = int(time.time())
        expires_at = now + ttl_seconds
        lease_id = new_id("lse")
        claims = {
            "lease_id": lease_id,
            "agent_name": agent_name,
            "iat": now,
            "exp": expires_at,
        }
        token = sign_lease_token(claims, self.secret)
        return self.store.create_lease(
            lease_id=lease_id,
            agent_name=agent_name,
            purpose=purpose,
            allowed_tools=tools,
            max_spend_cents=max_spend_cents,
            approval_above_cents=approval_above_cents,
            rules=rules or {},
            created_at=now,
            expires_at=expires_at,
            token=token,
        )

    def authenticate_token(self, token: str) -> Tuple[bool, Optional[Dict[str, Any]], int, str]:
        ok, claims, err = verify_lease_token(token, self.secret)
        if not ok:
            return False, None, 401, err
        lease = self.store.get_lease(claims["lease_id"])
        if not lease:
            return False, None, 401, "lease_not_found"
        if lease["revoked"]:
            return False, lease, 403, "lease_revoked"
        if int(time.time()) > lease["expires_at"]:
            return False, lease, 403, "lease_expired"
        return True, lease, 200, ""

    def get_manifest(self, token: str) -> Tuple[int, Dict[str, Any]]:
        ok, lease, code, err = self.authenticate_token(token)
        if not ok or not lease:
            return code, {"error": err}
        return 200, build_agent_manifest(lease, self.registry)

    def invoke(
        self,
        token: str,
        tool_name: str,
        args: Dict[str, Any],
        idempotency_key: Optional[str] = None,
    ) -> Tuple[int, Dict[str, Any]]:
        ok, lease, code, err = self.authenticate_token(token)
        if not ok or not lease:
            return code, {"status": "unauthorized", "error": err}

        lease_id = lease["lease_id"]
        args_hash = sha256_hex(canonical_json({"tool": tool_name, "args": args}))

        if idempotency_key:
            cached = self.store.get_idempotent(lease_id, idempotency_key)
            if cached:
                if cached["request_hash"] != args_hash:
                    return 409, {
                        "status": "idempotency_conflict",
                        "error": "idempotency_key was already used with different tool or arguments",
                    }
                # Only return cached terminal responses; pending approvals check live decision state.
                if cached["response"].get("status") != "approval_required":
                    return cached["status_code"], cached["response"]

        def _blocked(status_code: int, reason: str) -> Tuple[int, Dict[str, Any]]:
            receipt = self.store.append_audit(
                lease_id=lease_id,
                tool_name=tool_name,
                outcome="blocked",
                cost_cents=0,
                args_hash=args_hash,
                detail={"reason": reason},
            )
            payload = {
                "status": "blocked",
                "error": reason,
                "receipt": receipt,
            }
            if idempotency_key:
                self.store.save_idempotent(lease_id, idempotency_key, args_hash, status_code, payload)
            return status_code, payload

        if tool_name not in self.registry:
            return _blocked(404, f"unknown tool '{tool_name}'")
        if tool_name not in lease["allowed_tools"]:
            return _blocked(403, f"tool '{tool_name}' is not permitted by lease")

        spec = self.registry[tool_name]
        valid_schema, schema_err = validate_against_schema(args, spec.input_schema)
        if not valid_schema:
            return _blocked(400, schema_err)

        valid_rules, rule_err = check_lease_rules(spec, args, lease)
        if not valid_rules:
            return _blocked(403, rule_err)

        try:
            estimated_cents = spec.estimate_cost(args)
        except Exception as exc:
            return _blocked(400, str(exc))

        if estimated_cents > lease["remaining_cents"]:
            return _blocked(
                402,
                f"estimated cost {estimated_cents}c exceeds remaining lease budget {lease['remaining_cents']}c",
            )

        needs_approval = spec.always_require_approval or (
            lease["approval_above_cents"] > 0 and estimated_cents > lease["approval_above_cents"]
        )
        matched_approval = None
        if needs_approval:
            existing = self.store.find_approval_for_call(lease_id, tool_name, args_hash)
            if existing and existing["status"] == "rejected":
                return _blocked(403, f"human operator rejected hold {existing['hold_id']}")
            if existing and existing["status"] == "approved":
                matched_approval = existing
            else:
                reason = (
                    "tool always requires human sign-off"
                    if spec.always_require_approval
                    else f"cost {estimated_cents}c exceeds approval threshold {lease['approval_above_cents']}c"
                )
                hold = existing or self.store.create_approval(
                    lease_id=lease_id,
                    tool_name=tool_name,
                    args=args,
                    args_hash=args_hash,
                    estimated_cents=estimated_cents,
                    reason=reason,
                    idempotency_key=idempotency_key,
                )
                if not existing:
                    self.store.append_audit(
                        lease_id=lease_id,
                        tool_name=tool_name,
                        outcome="approval_required",
                        cost_cents=0,
                        args_hash=args_hash,
                        detail={"hold_id": hold["hold_id"], "estimated_cents": estimated_cents, "reason": reason},
                    )
                payload = {
                    "status": "approval_required",
                    "hold_id": hold["hold_id"],
                    "estimated_cents": estimated_cents,
                    "reason": reason,
                }
                if idempotency_key:
                    self.store.save_idempotent(lease_id, idempotency_key, args_hash, 202, payload)
                return 202, payload

        reserved, res_err, _ = self.store.reserve_budget(lease_id, estimated_cents)
        if not reserved:
            return _blocked(402, res_err)

        try:
            actual_cents, result = spec.handler(args)
        except Exception as exc:
            self.store.release_reservation(lease_id, estimated_cents)
            receipt = self.store.append_audit(
                lease_id=lease_id,
                tool_name=tool_name,
                outcome="failed",
                cost_cents=0,
                args_hash=args_hash,
                detail={"error": str(exc)},
            )
            payload = {"status": "failed", "error": str(exc), "receipt": receipt}
            if idempotency_key:
                self.store.save_idempotent(lease_id, idempotency_key, args_hash, 400, payload)
            return 400, payload

        self.store.settle_budget(lease_id, estimated_cents, actual_cents)
        if matched_approval:
            self.store.mark_approval_consumed(matched_approval["hold_id"])

        updated_lease = self.store.get_lease(lease_id)
        receipt = self.store.append_audit(
            lease_id=lease_id,
            tool_name=tool_name,
            outcome="allowed",
            cost_cents=actual_cents,
            args_hash=args_hash,
            detail={"result_keys": sorted(result.keys())},
        )
        payload = {
            "status": "ok",
            "tool": tool_name,
            "cost_cents": actual_cents,
            "remaining_cents": updated_lease["remaining_cents"] if updated_lease else 0,
            "result": result,
            "receipt": receipt,
        }
        if idempotency_key:
            self.store.save_idempotent(lease_id, idempotency_key, args_hash, 200, payload)
        return 200, payload

    def approve_hold(self, hold_id: str, decided_by: str = "operator", note: str = "") -> Optional[Dict[str, Any]]:
        return self.store.decide_approval(hold_id, approve=True, decided_by=decided_by, note=note)

    def reject_hold(self, hold_id: str, decided_by: str = "operator", note: str = "") -> Optional[Dict[str, Any]]:
        return self.store.decide_approval(hold_id, approve=False, decided_by=decided_by, note=note)
