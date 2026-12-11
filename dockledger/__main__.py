"""CLI entrypoint for DockLedger."""

from __future__ import annotations

import argparse
import json
import os
import sys

from .server import create_server
from .storage import DockLedgerStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="dockledger",
        description="DockLedger: Rollback-safe supplier invoice OCR & landed cost sync for Shopify.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    serve_cmd = sub.add_parser("serve", help="Start the DockLedger web UI and API server")
    serve_cmd.add_argument("--host", default=os.environ.get("DOCKLEDGER_HOST", "127.0.0.1"))
    serve_cmd.add_argument("--port", type=int, default=int(os.environ.get("DOCKLEDGER_PORT", "8765")))
    serve_cmd.add_argument("--db", default=os.environ.get("DOCKLEDGER_DB", ""))

    sample_cmd = sub.add_parser("sample", help="Seed a 3-document multi-currency sample packet and print summary")
    sample_cmd.add_argument("--db", default=os.environ.get("DOCKLEDGER_DB", ""))

    args = parser.parse_args(argv)

    if args.command == "serve":
        server = create_server(host=args.host, port=args.port, db_path=args.db or None)
        print(f"DockLedger running at http://{args.host}:{args.port}")
        print(
            "Claude API:",
            "LIVE (ANTHROPIC_API_KEY detected)"
            if os.environ.get("ANTHROPIC_API_KEY", "").strip()
            else "SANDBOX DEMO (set ANTHROPIC_API_KEY for live PDF OCR)",
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nStopping DockLedger.")
            server.server_close()
        return 0

    if args.command == "sample":
        store = DockLedgerStore(db_path=args.db or None)
        batch = store.create_sample_packet()
        print(json.dumps(batch["calculation"], indent=2))
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
