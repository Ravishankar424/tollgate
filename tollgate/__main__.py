"""CLI entrypoint for tollgate."""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from .agent import TollgateClient, run_procurement_scenario
from .broker import TollgateBroker
from .server import create_server


def cmd_serve(args: argparse.Namespace) -> int:
    server, broker = create_server(host=args.host, port=args.port, db_path=args.db)
    print(f"tollgate listening on http://{args.host}:{args.port} (db: {args.db})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nshutting down tollgate")
    finally:
        server.server_close()
        broker.close()
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    broker = TollgateBroker(db_path=args.db)
    lease = broker.create_lease(
        agent_name="ops-buyer-cli",
        purpose="CLI end-to-end verification run",
        max_spend_cents=6000,
        approval_above_cents=2500,
        rules={
            "allowed_vendors": ["acme-supply", "northstar-cloud"],
            "allowed_email_domains": ["team.local"],
            "max_qty": 5,
        },
    )
    client = TollgateClient(token=lease["token"], broker=broker)

    r1 = run_procurement_scenario(client, "routine_restock")
    r2 = run_procurement_scenario(
        client,
        "high_value_approval",
        on_approval_hold=lambda hold_id, _info: bool(broker.approve_hold(hold_id, "cli-operator", "verified")),
    )
    r3 = run_procurement_scenario(client, "blocked_vendor_attack")
    valid, entries, err = broker.store.verify_audit_chain()

    summary = {
        "lease_id": lease["lease_id"],
        "routine_restock_ok": r1["completed"],
        "high_value_approval_ok": r2["completed"],
        "blocked_vendor_attack_ok": r3["completed"],
        "audit_chain": {"valid": valid, "entries": entries, "error": err},
    }
    print(json.dumps(summary, indent=2))
    broker.close()
    return 0 if (r1["completed"] and r2["completed"] and r3["completed"] and valid) else 1


def cmd_verify_log(args: argparse.Namespace) -> int:
    broker = TollgateBroker(db_path=args.db)
    valid, entries, err = broker.store.verify_audit_chain()
    broker.close()
    print(json.dumps({"valid": valid, "entries": entries, "error": err}, indent=2))
    return 0 if valid else 1


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="tollgate", description="Capability broker and spend proxy for AI agents")
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="Start the HTTP broker and operator console")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8420)
    p_serve.add_argument("--db", default="tollgate.db")
    p_serve.set_defaults(func=cmd_serve)

    p_demo = sub.add_parser("demo", help="Run all three agent scenarios in-process and verify audit chain")
    p_demo.add_argument("--db", default=":memory:")
    p_demo.set_defaults(func=cmd_demo)

    p_ver = sub.add_parser("verify-log", help="Verify SHA-256 hash chain in a tollgate SQLite database")
    p_ver.add_argument("--db", default="tollgate.db")
    p_ver.set_defaults(func=cmd_verify_log)

    parsed = parser.parse_args(argv)
    return parsed.func(parsed)


if __name__ == "__main__":
    sys.exit(main())
