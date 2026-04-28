"""Tests for the proxy server's local endpoints.

Regression coverage for the GET /stats endpoint introduced for
https://github.com/jishanahmed-shaikh/token-budget-proxy/issues/1.
The endpoint is local — it never forwards to the upstream API — so
the tests run an in-process ``ProxyServer`` against a free local
port and exercise the handler over a real socket. They do *not*
require an upstream LLM endpoint to be reachable.
"""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.request

from tokenproxy.budget import BudgetConfig
from tokenproxy.server import ProxyServer


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _RunningProxy:
    """Context-manager wrapper around :class:`ProxyServer` for tests."""

    def __init__(self, **config_kwargs):
        self.port = _free_port()
        self.proxy = ProxyServer(
            config=BudgetConfig(**config_kwargs),
            host="127.0.0.1",
            port=self.port,
            verbose=False,
        )

    def __enter__(self):
        # ProxyServer.start(block=False) launches its own daemon thread.
        self.proxy.start(block=False)
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.05):
                    return self
            except OSError:
                time.sleep(0.01)
        raise RuntimeError("ProxyServer did not start within 3s")

    def __exit__(self, exc_type, exc, tb):
        self.proxy.stop()

    def get(self, path: str) -> tuple[int, str, dict[str, str]]:
        url = f"http://127.0.0.1:{self.port}{path}"
        req = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                return resp.status, resp.read().decode("utf-8"), dict(resp.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8"), dict(e.headers or {})


def test_stats_endpoint_returns_json_with_documented_fields():
    with _RunningProxy(max_tokens_total=100_000) as p:
        status, body, headers = p.get("/stats")

    assert status == 200, body
    assert headers.get("Content-Type", "").startswith("application/json")

    payload = json.loads(body)
    assert set(payload.keys()) == {
        "total_tokens_used",
        "request_count",
        "blocked_count",
        "tokens_last_minute",
        "budget_remaining",
    }
    # Fresh tracker — no prior requests.
    assert payload["total_tokens_used"] == 0
    assert payload["request_count"] == 0
    assert payload["blocked_count"] == 0
    assert payload["tokens_last_minute"] == 0
    assert payload["budget_remaining"] == 100_000


def test_stats_endpoint_reflects_tracker_state_after_request():
    with _RunningProxy(max_tokens_per_request=10_000, max_tokens_total=50_000) as p:
        # Mutate the tracker directly — no need to spin up a real
        # upstream just to push a count through.
        p.proxy.tracker.check_and_record(prompt_tokens=120, max_output_tokens=80)
        p.proxy.tracker.check_and_record(prompt_tokens=200, max_output_tokens=100)

        status, body, _ = p.get("/stats")

    assert status == 200
    payload = json.loads(body)
    assert payload["total_tokens_used"] == 120 + 80 + 200 + 100
    assert payload["request_count"] == 2
    assert payload["blocked_count"] == 0
    assert payload["budget_remaining"] == 50_000 - (120 + 80 + 200 + 100)


def test_stats_endpoint_reports_unbounded_budget_as_null():
    with _RunningProxy() as p:
        status, body, _ = p.get("/stats")

    assert status == 200
    payload = json.loads(body)
    # No max_tokens_total configured → budget_remaining is JSON null.
    assert payload["budget_remaining"] is None


def test_other_get_paths_are_still_forwarded_upstream():
    """The /stats short-circuit must not eat unrelated GETs.

    Without a real upstream the forward attempt fails with a
    connection error; the test only asserts that the proxy *tried*
    to forward (it did not return a stats payload).
    """
    with _RunningProxy() as p:
        # Point at a port that nothing is listening on so the
        # forward fails fast with HTTP 502.
        p.proxy.config.upstream_url = f"http://127.0.0.1:{_free_port()}"
        status, body, _ = p.get("/v1/models")

    # The handler returns 502 on upstream connection failure.
    assert status == 502
    # Body is NOT the /stats JSON.
    assert "total_tokens_used" not in body
