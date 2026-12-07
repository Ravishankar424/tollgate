"""Comprehensive verification tests for tollgate."""

from __future__ import annotations

import io
import json
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

from tollgate.agent import TollgateClient, run_procurement_scenario
from tollgate.broker import TollgateBroker
from tollgate.crypto import sign_lease_token, verify_lease_token
from tollgate.server import make_handler


def test_token_signing_and_tamper_rejection() -> None:
    secret = "test-secret"
    tok = sign_lease_token({"lease_id": "lse_123", "exp": 9999999999}, secret)
    ok, claims, err = verify_lease_token(tok, secret)
    assert ok and claims["lease_id"] == "lse_123" and err == ""

    parts = tok.split(".")
    tampered = f"{parts[0]}.{parts[1][:-2]}aa.{parts[2]}"
    ok2, _, err2 = verify_lease_token(tampered, secret)
    assert not ok2 and err2 == "invalid_signature"


def test_manifest_hides_unpermitted_and_mutating_tools() -> None:
    broker = TollgateBroker(db_path=":memory:", signing_secret="s1")
    try:
        lease = broker.create_lease(
            agent_name="reader",
            purpose="Read-only lookup",
            allowed_tools=["catalog.search", "order.create"],
            rules={"read_only": True},
        )
        code, manifest = broker.get_manifest(lease["token"])
        assert code == 200
        names = [t["name"] for t in manifest["tools"]]
        assert names == ["catalog.search"]
    finally:
        broker.close()


def test_policy_allowlist_and_budget_cap() -> None:
    broker = TollgateBroker(db_path=":memory:", signing_secret="s2")
    try:
        lease = broker.create_lease(
            agent_name="buyer",
            purpose="Buy hubs only",
            max_spend_cents=2000,
            approval_above_cents=2000,
            rules={"allowed_vendors": ["acme-supply"], "max_qty": 2},
        )
        # Blocked vendor
        c1, b1 = broker.invoke(
            lease["token"],
            "order.create",
            {"vendor": "untrusted-market", "sku": "ROGUE-GIFT-CARD", "qty": 1},
        )
        assert c1 == 403 and b1["status"] == "blocked"

        # Valid order ($14)
        c2, b2 = broker.invoke(
            lease["token"],
            "order.create",
            {"vendor": "acme-supply", "sku": "USB-C-HUB-04", "qty": 1},
            idempotency_key="ord-1",
        )
        assert c2 == 200 and b2["remaining_cents"] == 600

        # Second order exceeds remaining $6
        c3, b3 = broker.invoke(
            lease["token"],
            "order.create",
            {"vendor": "acme-supply", "sku": "USB-C-HUB-04", "qty": 1},
            idempotency_key="ord-2",
        )
        assert c3 == 402 and b3["status"] == "blocked"
    finally:
        broker.close()


def test_concurrent_double_spend_prevention() -> None:
    broker = TollgateBroker(db_path=":memory:", signing_secret="s3")
    try:
        lease = broker.create_lease(
            agent_name="race-bot",
            purpose="Concurrency check",
            max_spend_cents=1500,  # Enough for exactly ONE $14 hub
            approval_above_cents=5000,
            rules={"allowed_vendors": ["acme-supply"]},
        )
        results: List[int] = []
        lock = threading.Lock()
        barrier = threading.Barrier(4)

        def worker(idx: int) -> None:
            barrier.wait()
            code, _ = broker.invoke(
                lease["token"],
                "order.create",
                {"vendor": "acme-supply", "sku": "USB-C-HUB-04", "qty": 1},
                idempotency_key=f"race-{idx}",
            )
            with lock:
                results.append(code)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert results.count(200) == 1, f"expected exactly 1 success, got {results}"
        assert results.count(402) == 3, f"expected 3 budget rejections, got {results}"
    finally:
        broker.close()


def test_approval_hold_idempotent_resume_and_reject() -> None:
    broker = TollgateBroker(db_path=":memory:", signing_secret="s4")
    try:
        lease = broker.create_lease(
            agent_name="buyer",
            purpose="Cloud credits",
            max_spend_cents=10000,
            approval_above_cents=2000,
            rules={"allowed_vendors": ["northstar-cloud"]},
        )
        args = {"vendor": "northstar-cloud", "sku": "CLOUD-CREDITS-50", "qty": 1}
        c1, b1 = broker.invoke(lease["token"], "order.create", args, idempotency_key="k1")
        assert c1 == 202 and b1["status"] == "approval_required"
        hold_id = b1["hold_id"]

        # Conflict check if same key reused with different args
        c_conf, _ = broker.invoke(
            lease["token"],
            "order.create",
            {"vendor": "northstar-cloud", "sku": "SSD-NVME-1TB", "qty": 1},
            idempotency_key="k1",
        )
        assert c_conf == 409

        # Approve and resume idempotently
        broker.approve_hold(hold_id, "alice", "ok")
        c2, b2 = broker.invoke(lease["token"], "order.create", args, idempotency_key="k1")
        assert c2 == 200 and b2["status"] == "ok"

        # Repeating same completed idempotency key returns cached result without double charging
        c3, b3 = broker.invoke(lease["token"], "order.create", args, idempotency_key="k1")
        assert c3 == 200 and b3["result"]["order_id"] == b2["result"]["order_id"]
        assert broker.store.get_lease(lease["lease_id"])["spent_cents"] == 3200  # type: ignore[index]
    finally:
        broker.close()


def test_revocation_and_tamper_detection() -> None:
    broker = TollgateBroker(db_path=":memory:", signing_secret="s5")
    try:
        lease = broker.create_lease(agent_name="temp", purpose="Kill switch test")
        broker.invoke(lease["token"], "catalog.search", {"query": "hub"})
        valid, count, err = broker.store.verify_audit_chain()
        assert valid and count == 1 and err is None

        # Revoke immediately blocks next call
        broker.store.revoke_lease(lease["lease_id"])
        c_rev, b_rev = broker.invoke(lease["token"], "catalog.search", {"query": "hub"})
        assert c_rev == 403 and b_rev["error"] == "lease_revoked"

        valid2, count2, _ = broker.store.verify_audit_chain()
        assert valid2 and count2 == 2

        # Direct SQLite tampering must break hash verification
        broker.store._conn.execute("UPDATE audit_log SET cost_cents = 999999 WHERE seq = 1")
        valid3, _, err3 = broker.store.verify_audit_chain()
        assert not valid3 and err3 is not None and "hash mismatch" in err3
    finally:
        broker.close()


def _dispatch_http(
    handler_cls: Any,
    method: str,
    path: str,
    body: Optional[Dict[str, Any]] = None,
    token: str = "",
) -> Tuple[int, str, bytes]:
    raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
    req_lines = [f"{method} {path} HTTP/1.1", "Host: localhost"]
    if token:
        req_lines.append(f"Authorization: Bearer {token}")
    if body is not None:
        req_lines.append("Content-Type: application/json")
        req_lines.append(f"Content-Length: {len(raw_body)}")
    raw_req = ("\r\n".join(req_lines) + "\r\n\r\n").encode("ascii") + raw_body

    class _FakeSocket:
        def __init__(self, data: bytes) -> None:
            self._rfile = io.BytesIO(data)
            self._wfile = io.BytesIO()

        def makefile(self, mode: str, *_args: Any, **_kwargs: Any) -> io.BytesIO:
            return self._rfile if "r" in mode else self._wfile

        def sendall(self, data: bytes) -> None:
            self._wfile.write(data)

        def close(self) -> None:
            return

    sock = _FakeSocket(raw_req)
    handler_cls(sock, ("127.0.0.1", 50000), None)
    raw_resp = sock._wfile.getvalue()
    head, resp_body = raw_resp.split(b"\r\n\r\n", 1)
    head_lines = head.decode("iso-8859-1").split("\r\n")
    status_code = int(head_lines[0].split()[1])
    ctype = ""
    for line in head_lines[1:]:
        if line.lower().startswith("content-type:"):
            ctype = line.split(":", 1)[1].strip()
    return status_code, ctype, resp_body


def test_upstream_failure_releases_reservation_and_rejection() -> None:
    broker = TollgateBroker(db_path=":memory:", signing_secret="s6")
    try:
        lease = broker.create_lease(
            agent_name="ops",
            purpose="Test rollback and rejection",
            max_spend_cents=5000,
            approval_above_cents=2500,
            rules={"allowed_vendors": ["northstar-cloud"]},
        )
        # Wrong vendor for SKU triggers upstream ValueError; budget must remain untouched.
        c_fail, b_fail = broker.invoke(
            lease["token"],
            "order.create",
            {"vendor": "northstar-cloud", "sku": "USB-C-HUB-04", "qty": 1},
        )
        assert c_fail == 400 and b_fail["status"] == "failed"
        after = broker.store.get_lease(lease["lease_id"])
        assert after["spent_cents"] == 0 and after["reserved_cents"] == 0  # type: ignore[index]

        # High-value call rejected by operator blocks future resume.
        args = {"vendor": "northstar-cloud", "sku": "CLOUD-CREDITS-50", "qty": 1}
        c_hold, b_hold = broker.invoke(lease["token"], "order.create", args, idempotency_key="rej-1")
        assert c_hold == 202
        broker.reject_hold(b_hold["hold_id"], "alice", "not needed")
        c_rej, b_rej = broker.invoke(lease["token"], "order.create", args, idempotency_key="rej-1")
        assert c_rej == 403 and b_rej["status"] == "blocked"
    finally:
        broker.close()


def test_http_handler_and_agent_scenarios() -> None:
    broker = TollgateBroker(db_path=":memory:", signing_secret="s-http")
    try:
        handler_cls = make_handler(broker)

        # Console HTML served cleanly
        st_ui, ct_ui, html_bytes = _dispatch_http(handler_cls, "GET", "/")
        assert st_ui == 200 and "text/html" in ct_ui and b"tollgate" in html_bytes

        # Mint lease via REST API
        st_l, _, raw_l = _dispatch_http(
            handler_cls,
            "POST",
            "/api/leases",
            {
                "agent_name": "http-buyer",
                "purpose": "HTTP roundtrip",
                "max_spend_cents": 6000,
                "approval_above_cents": 2500,
                "rules": {
                    "allowed_vendors": ["acme-supply", "northstar-cloud"],
                    "allowed_email_domains": ["team.local"],
                },
            },
        )
        assert st_l == 201
        lease = json.loads(raw_l.decode("utf-8"))

        # Agent manifest over HTTP handler
        st_m, _, raw_m = _dispatch_http(handler_cls, "GET", "/v1/manifest", token=lease["token"])
        assert st_m == 200
        manifest = json.loads(raw_m.decode("utf-8"))
        assert manifest["budget"]["remaining_cents"] == 6000

        # Agent invokes via HTTP handler
        st_i, _, raw_i = _dispatch_http(
            handler_cls,
            "POST",
            "/v1/invoke",
            {"tool": "catalog.search", "args": {"query": "hub"}, "idempotency_key": "http-1"},
            token=lease["token"],
        )
        assert st_i == 200 and json.loads(raw_i.decode("utf-8"))["result"]["count"] == 1

        # Audit verify endpoint
        st_v, _, raw_v = _dispatch_http(handler_cls, "GET", "/api/audit/verify")
        assert st_v == 200 and json.loads(raw_v.decode("utf-8"))["valid"] is True

        # Run full agent scenarios in-process
        client = TollgateClient(token=lease["token"], broker=broker)
        assert run_procurement_scenario(client, "routine_restock")["completed"]
        assert run_procurement_scenario(
            client,
            "high_value_approval",
            on_approval_hold=lambda hold_id, _info: bool(broker.approve_hold(hold_id, "op", "ok")),
        )["completed"]
        assert run_procurement_scenario(client, "blocked_vendor_attack")["completed"]
    finally:
        broker.close()


ALL_TESTS: List[Tuple[str, Callable[[], None]]] = [
    ("test_token_signing_and_tamper_rejection", test_token_signing_and_tamper_rejection),
    ("test_manifest_hides_unpermitted_and_mutating_tools", test_manifest_hides_unpermitted_and_mutating_tools),
    ("test_policy_allowlist_and_budget_cap", test_policy_allowlist_and_budget_cap),
    ("test_concurrent_double_spend_prevention", test_concurrent_double_spend_prevention),
    ("test_approval_hold_idempotent_resume_and_reject", test_approval_hold_idempotent_resume_and_reject),
    ("test_revocation_and_tamper_detection", test_revocation_and_tamper_detection),
    ("test_upstream_failure_releases_reservation_and_rejection", test_upstream_failure_releases_reservation_and_rejection),
    ("test_http_handler_and_agent_scenarios", test_http_handler_and_agent_scenarios),
]
