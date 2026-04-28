"""
HTTP proxy server for token-budget-proxy.

The server listens on a local port and forwards requests to the
configured upstream API after checking the token budget.  It uses
only the Python standard library (``http.server`` + ``urllib``).
"""

from __future__ import annotations

import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Optional

from tokenproxy.budget import BudgetConfig, BudgetTracker
from tokenproxy.tokenizer import count_request_tokens, extract_max_tokens

# ANSI colours for server log output
_GREEN  = "\033[92m"
_YELLOW = "\033[93m"
_RED    = "\033[91m"
_RESET  = "\033[0m"
_DIM    = "\033[2m"


def _log(level: str, msg: str) -> None:
    colours = {"INFO": _GREEN, "WARN": _YELLOW, "BLOCK": _RED, "ERROR": _RED}
    c = colours.get(level, "")
    print(f"  {c}[{level}]{_RESET} {msg}", file=sys.stderr)


class _ProxyHandler(BaseHTTPRequestHandler):
    """HTTP request handler that enforces the token budget."""

    # Injected by ProxyServer before the server starts
    tracker: BudgetTracker
    config: BudgetConfig
    verbose: bool

    # ------------------------------------------------------------------
    # Request handling
    # ------------------------------------------------------------------

    def do_POST(self) -> None:
        self._handle_request("POST")

    def do_GET(self) -> None:
        # Local proxy endpoints — handled here, never forwarded.
        # See https://github.com/jishanahmed-shaikh/token-budget-proxy/issues/1.
        if self.path == "/stats":
            self._send_stats()
            return
        # Pass everything else (e.g. /v1/models) straight through.
        self._forward_raw(b"", "GET")

    def _send_stats(self) -> None:
        """Return live :class:`BudgetTracker.stats()` output as JSON.

        Matches the response shape documented in the repo's
        ``BudgetTracker.stats`` docstring — no field reshaping happens
        here so a future stats addition flows through automatically.
        """
        body = json.dumps(self.tracker.stats()).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        if self.verbose:
            _log("INFO", "GET /stats")

    def _handle_request(self, method: str) -> None:
        length = int(self.headers.get("Content-Length", 0))
        body_bytes = self.rfile.read(length) if length else b""

        # Parse body for token counting
        try:
            body = json.loads(body_bytes) if body_bytes else {}
        except json.JSONDecodeError:
            body = {}

        prompt_tokens     = count_request_tokens(body)
        max_output_tokens = extract_max_tokens(body)

        allowed, reason = self.tracker.check_and_record(
            prompt_tokens=prompt_tokens,
            max_output_tokens=max_output_tokens,
            path=self.path,
        )

        if self.verbose:
            _log("INFO", f"{method} {self.path} — prompt={prompt_tokens}t max_out={max_output_tokens}t")

        if not allowed:
            _log("BLOCK", f"{self.path} — {reason}")
            self._send_error(429, reason)
            return

        self._forward_raw(body_bytes, method)

    def _forward_raw(self, body_bytes: bytes, method: str) -> None:
        """Forward the request to the upstream API and relay the response."""
        upstream = self.config.upstream_url.rstrip("/") + self.path
        headers  = {
            k: v for k, v in self.headers.items()
            if k.lower() not in ("host", "content-length")
        }
        if self.config.upstream_api_key:
            headers["Authorization"] = f"Bearer {self.config.upstream_api_key}"

        req = urllib.request.Request(
            upstream,
            data=body_bytes or None,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                resp_body = resp.read()
                self.send_response(resp.status)
                for k, v in resp.headers.items():
                    if k.lower() not in ("transfer-encoding",):
                        self.send_header(k, v)
                self.send_header("Content-Length", str(len(resp_body)))
                self.end_headers()
                self.wfile.write(resp_body)
        except urllib.error.HTTPError as exc:
            body = exc.read()
            self.send_response(exc.code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except urllib.error.URLError as exc:
            _log("ERROR", f"Upstream unreachable: {exc}")
            self._send_error(502, f"Upstream unreachable: {exc}")

    def _send_error(self, code: int, message: str) -> None:
        body = json.dumps({
            "error": {
                "message": message,
                "type":    "token_budget_exceeded" if code == 429 else "proxy_error",
                "code":    code,
            }
        }).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args) -> None:  # noqa: ANN001
        # Suppress default BaseHTTPRequestHandler logging
        if self.verbose:
            _log("INFO", fmt % args)


class ProxyServer:
    """The token-budget proxy server.

    Parameters
    ----------
    config:
        :class:`~tokenproxy.budget.BudgetConfig` with limits and upstream URL.
    host:
        Interface to bind to (default: ``"127.0.0.1"``).
    port:
        Port to listen on (default: ``8080``).
    verbose:
        If ``True``, log every request to stderr.
    """

    def __init__(
        self,
        config: BudgetConfig,
        host: str = "127.0.0.1",
        port: int = 8080,
        verbose: bool = True,
    ) -> None:
        self.config  = config
        self.host    = host
        self.port    = port
        self.verbose = verbose
        self.tracker = BudgetTracker(config)
        self._server: Optional[HTTPServer] = None

    def start(self, block: bool = True) -> None:
        """Start the proxy server.

        Parameters
        ----------
        block:
            If ``True`` (default), block until the server is stopped.
            If ``False``, start in a background daemon thread.
        """
        # Inject dependencies into the handler class
        handler = type("Handler", (_ProxyHandler,), {
            "tracker": self.tracker,
            "config":  self.config,
            "verbose": self.verbose,
        })

        self._server = HTTPServer((self.host, self.port), handler)
        _log("INFO", f"Token-budget proxy listening on http://{self.host}:{self.port}")
        _log("INFO", f"Upstream: {self.config.upstream_url}")
        _log("INFO", f"Per-request limit: {self.config.max_tokens_per_request} tokens")
        if self.config.max_tokens_per_minute:
            _log("INFO", f"Per-minute limit:  {self.config.max_tokens_per_minute} tokens")
        if self.config.max_tokens_total:
            _log("INFO", f"Session budget:    {self.config.max_tokens_total} tokens")

        if block:
            try:
                self._server.serve_forever()
            except KeyboardInterrupt:
                _log("INFO", "Shutting down.")
        else:
            t = threading.Thread(target=self._server.serve_forever, daemon=True)
            t.start()

    def stop(self) -> None:
        """Stop the proxy server."""
        if self._server:
            self._server.shutdown()

    @property
    def stats(self) -> dict:
        """Return current budget usage statistics."""
        return self.tracker.stats()


def start_proxy(
    config: BudgetConfig,
    host: str = "127.0.0.1",
    port: int = 8080,
    verbose: bool = True,
    block: bool = True,
) -> ProxyServer:
    """Convenience function to create and start a :class:`ProxyServer`.

    Parameters
    ----------
    config:
        Budget configuration.
    host:
        Bind address.
    port:
        Listen port.
    verbose:
        Log requests to stderr.
    block:
        Block the calling thread.

    Returns
    -------
    ProxyServer
        The running server instance.
    """
    server = ProxyServer(config, host=host, port=port, verbose=verbose)
    server.start(block=block)
    return server
