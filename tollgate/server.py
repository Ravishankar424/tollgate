"""HTTP server exposing the tollgate agent API and operator web console."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import unquote, urlparse

from .agent import TollgateClient, run_procurement_scenario
from .broker import TollgateBroker

STATIC_INDEX = Path(__file__).resolve().parent / "static" / "index.html"


def make_handler(broker: TollgateBroker) -> type[BaseHTTPRequestHandler]:
    class TollgateHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_html(self, html_bytes: bytes) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html_bytes)))
            self.end_headers()
            self.wfile.write(html_bytes)

        def _read_json(self) -> Tuple[bool, Dict[str, Any]]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length == 0:
                return True, {}
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
                return isinstance(data, dict), data if isinstance(data, dict) else {}
            except Exception:
                return False, {}

        def _bearer_token(self) -> str:
            auth = self.headers.get("Authorization", "")
            if auth.lower().startswith("bearer "):
                return auth[7:].strip()
            return ""

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path == "/" or path == "/index.html":
                self._send_html(STATIC_INDEX.read_bytes())
                return
            if path == "/healthz":
                self._send_json(200, {"status": "ok"})
                return
            if path == "/v1/manifest":
                code, payload = broker.get_manifest(self._bearer_token())
                self._send_json(code, payload)
                return
            if path == "/api/state":
                valid, count, err = broker.store.verify_audit_chain()
                self._send_json(
                    200,
                    {
                        "leases": broker.store.list_leases(),
                        "approvals": broker.store.list_approvals(),
                        "audit": broker.store.list_audit(limit=50),
                        "chain": {"valid": valid, "entries": count, "error": err},
                        "orders": list(broker.upstream.orders.values()),
                        "notifications": list(broker.upstream.notifications),
                    },
                )
                return
            if path == "/api/audit/verify":
                valid, count, err = broker.store.verify_audit_chain()
                self._send_json(200, {"valid": valid, "entries": count, "error": err})
                return
            self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            ok_json, body = self._read_json()
            if not ok_json:
                self._send_json(400, {"error": "invalid_json"})
                return

            if path == "/v1/invoke":
                tool = body.get("tool", "")
                args = body.get("args", {})
                idem = body.get("idempotency_key") or self.headers.get("Idempotency-Key")
                code, payload = broker.invoke(self._bearer_token(), tool, args, idempotency_key=idem)
                self._send_json(code, payload)
                return

            if path == "/api/leases":
                try:
                    lease = broker.create_lease(
                        agent_name=body.get("agent_name") or "agent-01",
                        purpose=body.get("purpose") or "General tool lease",
                        allowed_tools=body.get("allowed_tools"),
                        max_spend_cents=int(body.get("max_spend_cents", 5000)),
                        approval_above_cents=int(body.get("approval_above_cents", 2500)),
                        ttl_seconds=int(body.get("ttl_seconds", 3600)),
                        rules=body.get("rules") or {},
                    )
                    self._send_json(201, lease)
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            if path.startswith("/api/leases/") and path.endswith("/revoke"):
                lease_id = unquote(path.split("/")[3])
                lease = broker.store.revoke_lease(lease_id)
                if not lease:
                    self._send_json(404, {"error": "lease_not_found"})
                    return
                self._send_json(200, lease)
                return

            if path.startswith("/api/approvals/") and path.endswith("/decide"):
                hold_id = unquote(path.split("/")[3])
                approve = bool(body.get("approve", False))
                note = str(body.get("note", ""))
                hold = broker.store.decide_approval(hold_id, approve=approve, decided_by="operator", note=note)
                if not hold:
                    self._send_json(404, {"error": "hold_not_found"})
                    return
                self._send_json(200, hold)
                return

            if path == "/api/demo/run":
                lease_id = body.get("lease_id", "")
                scenario = body.get("scenario", "routine_restock")
                lease = broker.store.get_lease(lease_id)
                if not lease:
                    self._send_json(404, {"error": "lease_not_found"})
                    return
                client = TollgateClient(token=lease["token"], broker=broker)
                try:
                    result = run_procurement_scenario(client, scenario=scenario)
                    self._send_json(200, result)
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            if path == "/api/demo/resume":
                hold_id = body.get("hold_id", "")
                hold = broker.store.get_approval(hold_id)
                if not hold:
                    self._send_json(404, {"error": "hold_not_found"})
                    return
                lease = broker.store.get_lease(hold["lease_id"])
                if not lease:
                    self._send_json(404, {"error": "lease_not_found"})
                    return
                code, resp = broker.invoke(
                    lease["token"],
                    hold["tool_name"],
                    hold["args"],
                    idempotency_key=hold["idempotency_key"],
                )
                self._send_json(code, resp)
                return

            self._send_json(404, {"error": "not_found"})

    return TollgateHandler


def create_server(host: str = "127.0.0.1", port: int = 8420, db_path: str = "tollgate.db") -> Tuple[ThreadingHTTPServer, TollgateBroker]:
    broker = TollgateBroker(db_path=db_path)
    if not broker.store.list_leases():
        broker.create_lease(
            agent_name="ops-buyer-01",
            purpose="Default demo lease for office and sandbox orders",
            max_spend_cents=5000,
            approval_above_cents=2500,
            rules={
                "allowed_vendors": ["acme-supply", "northstar-cloud"],
                "allowed_email_domains": ["team.local"],
                "max_qty": 5,
            },
        )
    server = ThreadingHTTPServer((host, port), make_handler(broker))
    return server, broker
