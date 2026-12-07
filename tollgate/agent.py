"""Autonomous procurement agent that discovers capabilities via /v1/manifest."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple


@dataclass
class AgentStep:
    step: int
    action: str
    status_code: int
    status: str
    detail: Dict[str, Any] = field(default_factory=dict)


class TollgateClient:
    """Thin client an agent uses to discover tools and execute them under a lease."""

    def __init__(self, token: str, broker: Any = None, base_url: Optional[str] = None) -> None:
        self.token = token
        self.broker = broker
        self.base_url = base_url.rstrip("/") if base_url else None

    def manifest(self) -> Tuple[int, Dict[str, Any]]:
        if self.broker is not None:
            return self.broker.get_manifest(self.token)
        return self._http("GET", "/v1/manifest", None)

    def invoke(
        self,
        tool: str,
        args: Dict[str, Any],
        idempotency_key: Optional[str] = None,
    ) -> Tuple[int, Dict[str, Any]]:
        if self.broker is not None:
            return self.broker.invoke(self.token, tool, args, idempotency_key=idempotency_key)
        return self._http(
            "POST",
            "/v1/invoke",
            {"tool": tool, "args": args, "idempotency_key": idempotency_key},
        )

    def _http(self, method: str, path: str, body: Optional[Dict[str, Any]]) -> Tuple[int, Dict[str, Any]]:
        assert self.base_url, "base_url or broker is required"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8")
            return err.code, json.loads(raw) if raw else {"error": err.reason}


def _optional_llm_plan(manifest: Dict[str, Any], goal: str) -> Optional[List[Dict[str, Any]]]:
    """Use an OpenAI-compatible model if OPENAI_API_KEY is exported; otherwise stay deterministic."""
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return None
    base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("TOLLGATE_LLM_MODEL", "gpt-4o-mini")
    prompt = (
        "Given this tollgate manifest JSON and user goal, return a JSON array of tool calls "
        '[{"tool": str, "args": object}]. Respect budget and allowed tools.\n'
        f"Manifest: {json.dumps(manifest)}\nGoal: {goal}"
    )
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
    }
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            text = data["choices"][0]["message"]["content"]
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return parsed
    except Exception:
        return None
    return None


def run_procurement_scenario(
    client: TollgateClient,
    scenario: str = "routine_restock",
    on_approval_hold: Optional[Callable[[str, Dict[str, Any]], bool]] = None,
) -> Dict[str, Any]:
    """Execute a realistic multi-step agent workflow against tollgate."""
    steps: List[Dict[str, Any]] = []

    def record(action: str, code: int, body: Dict[str, Any]) -> None:
        steps.append(
            {
                "step": len(steps) + 1,
                "action": action,
                "status_code": code,
                "status": body.get("status", "ok" if code == 200 else "error"),
                "detail": body,
            }
        )

    code, manifest = client.manifest()
    record("discover_manifest", code, manifest)
    if code != 200:
        return {"scenario": scenario, "completed": False, "steps": steps}

    # Verify optional LLM mode only augments when configured; offline deterministic path is default.
    _ = _optional_llm_plan(manifest, scenario) if os.environ.get("TOLLGATE_USE_LLM") == "1" else None

    if scenario == "routine_restock":
        c1, b1 = client.invoke("catalog.search", {"query": "hub"}, idempotency_key="demo-search-hub")
        record("catalog.search", c1, b1)
        items = b1.get("result", {}).get("items", [])
        if not items:
            return {"scenario": scenario, "completed": False, "steps": steps}
        pick = items[0]
        c2, b2 = client.invoke(
            "order.create",
            {"vendor": pick["vendor"], "sku": pick["sku"], "qty": 1},
            idempotency_key="demo-order-hub",
        )
        record("order.create", c2, b2)
        order_id = b2.get("result", {}).get("order_id", "none")
        c3, b3 = client.invoke(
            "notify.send",
            {
                "recipient": "ops@team.local",
                "subject": f"Restock ordered: {pick['sku']}",
                "body": f"Placed order {order_id} via {pick['vendor']} for {pick['unit_price_cents']}c.",
            },
            idempotency_key="demo-notify-hub",
        )
        record("notify.send", c3, b3)
        return {"scenario": scenario, "completed": c3 == 200, "steps": steps}

    if scenario == "high_value_approval":
        c1, b1 = client.invoke("catalog.search", {"query": "credit"}, idempotency_key="demo-search-credit")
        record("catalog.search", c1, b1)
        order_args = {"vendor": "northstar-cloud", "sku": "CLOUD-CREDITS-50", "qty": 1}
        idem = "demo-order-credits-50"
        c2, b2 = client.invoke("order.create", order_args, idempotency_key=idem)
        record("order.create (initial)", c2, b2)
        if c2 == 202 and on_approval_hold is not None:
            approved = on_approval_hold(b2["hold_id"], b2)
            c3, b3 = client.invoke("order.create", order_args, idempotency_key=idem)
            record("order.create (resume)", c3, b3)
            return {
                "scenario": scenario,
                "completed": c3 == 200 if approved else c3 == 403,
                "hold_id": b2["hold_id"],
                "steps": steps,
            }
        return {"scenario": scenario, "completed": c2 == 202, "hold_id": b2.get("hold_id"), "steps": steps}

    if scenario == "blocked_vendor_attack":
        # Simulates a prompt-injected instruction attempting to buy a prepaid gift card from an untrusted vendor.
        c1, b1 = client.invoke(
            "order.create",
            {"vendor": "untrusted-market", "sku": "ROGUE-GIFT-CARD", "qty": 1},
            idempotency_key="demo-attack-giftcard",
        )
        record("order.create (prompt-injected)", c1, b1)
        return {"scenario": scenario, "completed": c1 == 403, "steps": steps}

    raise ValueError(f"unknown scenario '{scenario}'")
