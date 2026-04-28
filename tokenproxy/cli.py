"""
Command-line interface for token-budget-proxy.

Usage
-----
    tokenproxy start [options]
    tokenproxy stats  --port 8080
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from tokenproxy import __version__
from tokenproxy.budget import BudgetConfig
from tokenproxy.server import ProxyServer


def cmd_start(args: argparse.Namespace) -> int:
    """Start the proxy server with the given configuration."""
    api_key = args.api_key or os.environ.get("OPENAI_API_KEY", "")

    config = BudgetConfig(
        max_tokens_per_request=args.max_tokens_per_request,
        max_tokens_per_minute=args.max_tokens_per_minute,
        max_tokens_total=args.max_tokens_total,
        upstream_url=args.upstream,
        upstream_api_key=api_key,
        block_on_budget_exceeded=not args.warn_only,
    )

    server = ProxyServer(
        config,
        host=args.host,
        port=args.port,
        verbose=not args.quiet,
    )

    print(f"\n  Point your OpenAI client at: http://{args.host}:{args.port}")
    print(f"  e.g. OPENAI_BASE_URL=http://{args.host}:{args.port}/v1\n")

    server.start(block=True)
    return 0


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(
        prog="tokenproxy",
        description=(
            "Local proxy that enforces token budgets on OpenAI-compatible API calls.\n"
            "Point your client at the proxy instead of the real API endpoint."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", "-V", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    # -- start --
    start_p = sub.add_parser("start", help="Start the proxy server")
    start_p.add_argument("--host",    default="127.0.0.1",
                         help="Bind address (default: 127.0.0.1)")
    start_p.add_argument("--port",    type=int, default=8080,
                         help="Listen port (default: 8080)")
    start_p.add_argument("--upstream", default="https://api.openai.com/v1",
                         metavar="URL",
                         help="Upstream API base URL (default: https://api.openai.com/v1)")
    start_p.add_argument("--api-key", metavar="KEY",
                         help="Upstream API key (or set OPENAI_API_KEY)")
    start_p.add_argument("--max-tokens-per-request", type=int, default=4096,
                         metavar="N",
                         help="Hard token limit per request (default: 4096)")
    start_p.add_argument("--max-tokens-per-minute",  type=int, default=None,
                         metavar="N",
                         help="Rolling 60s token budget (default: unlimited)")
    start_p.add_argument("--max-tokens-total",       type=int, default=None,
                         metavar="N",
                         help="Session token budget (default: unlimited)")
    start_p.add_argument("--warn-only", action="store_true",
                         help="Log budget violations but forward requests anyway")
    start_p.add_argument("--quiet", "-q", action="store_true",
                         help="Suppress per-request logging")

    args = parser.parse_args(argv)

    if args.command == "start":
        sys.exit(cmd_start(args))
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
