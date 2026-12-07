"""Tool registry, machine-readable manifest, and argument policy validation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Tuple


@dataclass
class ToolSpec:
    name: str
    description: str
    mutating: bool
    always_require_approval: bool
    input_schema: Dict[str, Any]
    estimate_cost: Callable[[Dict[str, Any]], int]
    handler: Callable[[Dict[str, Any]], Tuple[int, Dict[str, Any]]]


def validate_against_schema(args: Any, schema: Dict[str, Any]) -> Tuple[bool, str]:
    if not isinstance(args, dict):
        return False, "arguments must be a JSON object"
    required = schema.get("required", [])
    props = schema.get("properties", {})
    for field in required:
        if field not in args:
            return False, f"missing required field '{field}'"
    if schema.get("additionalProperties", False) is False:
        unknown = [k for k in args if k not in props]
        if unknown:
            return False, f"unexpected field(s): {', '.join(unknown)}"
    for key, val in args.items():
        spec = props.get(key)
        if not spec:
            continue
        expected_type = spec.get("type")
        if expected_type == "string":
            if not isinstance(val, str) or not val.strip():
                return False, f"field '{key}' must be a non-empty string"
            if "enum" in spec and val not in spec["enum"]:
                return False, f"field '{key}' must be one of {spec['enum']}"
            if "maxLength" in spec and len(val) > spec["maxLength"]:
                return False, f"field '{key}' exceeds maxLength {spec['maxLength']}"
        elif expected_type == "integer":
            if isinstance(val, bool) or not isinstance(val, int):
                return False, f"field '{key}' must be an integer"
            if "minimum" in spec and val < spec["minimum"]:
                return False, f"field '{key}' must be >= {spec['minimum']}"
            if "maximum" in spec and val > spec["maximum"]:
                return False, f"field '{key}' must be <= {spec['maximum']}"
    return True, ""


def check_lease_rules(tool: ToolSpec, args: Dict[str, Any], lease: Dict[str, Any]) -> Tuple[bool, str]:
    """Enforce lease-level parameter restrictions beyond static JSON schema."""
    rules = lease.get("rules", {})
    if rules.get("read_only") and tool.mutating:
        return False, "lease is read-only; mutating tools are blocked"

    allowed_vendors = rules.get("allowed_vendors")
    if allowed_vendors and "vendor" in args:
        if args["vendor"] not in allowed_vendors:
            return False, f"vendor '{args['vendor']}' is not in lease allowlist {allowed_vendors}"

    allowed_skus = rules.get("allowed_skus")
    if allowed_skus and "sku" in args:
        if args["sku"] not in allowed_skus:
            return False, f"sku '{args['sku']}' is not in lease allowlist"

    max_qty = rules.get("max_qty")
    if max_qty is not None and "qty" in args:
        if args["qty"] > int(max_qty):
            return False, f"qty {args['qty']} exceeds lease max_qty {max_qty}"

    allowed_domains = rules.get("allowed_email_domains")
    if allowed_domains and "recipient" in args:
        recipient = str(args["recipient"])
        domain = recipient.split("@")[-1].lower() if "@" in recipient else ""
        if domain not in [d.lower() for d in allowed_domains]:
            return False, f"recipient domain '{domain}' is not allowed"

    return True, ""


def build_agent_manifest(lease: Dict[str, Any], registry: Dict[str, ToolSpec]) -> Dict[str, Any]:
    """Return only the tools and constraints relevant to this lease."""
    allowed = set(lease["allowed_tools"])
    tools_out: List[Dict[str, Any]] = []
    for name, spec in registry.items():
        if name not in allowed:
            continue
        if lease["rules"].get("read_only") and spec.mutating:
            continue
        tools_out.append(
            {
                "name": spec.name,
                "description": spec.description,
                "mutating": spec.mutating,
                "always_require_approval": spec.always_require_approval,
                "input_schema": spec.input_schema,
            }
        )
    return {
        "protocol": "tollgate/v1",
        "lease_id": lease["lease_id"],
        "agent_name": lease["agent_name"],
        "purpose": lease["purpose"],
        "budget": {
            "currency": "USD",
            "max_spend_cents": lease["max_spend_cents"],
            "spent_cents": lease["spent_cents"],
            "reserved_cents": lease["reserved_cents"],
            "remaining_cents": lease["remaining_cents"],
            "approval_above_cents": lease["approval_above_cents"],
        },
        "rules": lease["rules"],
        "expires_at": lease["expires_at"],
        "tools": tools_out,
    }
