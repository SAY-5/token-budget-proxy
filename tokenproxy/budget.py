"""
Budget configuration and enforcement for token-budget-proxy.

A :class:`BudgetConfig` defines the token limits and the upstream
API target.  A :class:`BudgetTracker` maintains running totals and
decides whether a request should be allowed or blocked.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Dict, Optional


@dataclass
class BudgetConfig:
    """Configuration for the token budget proxy.

    Parameters
    ----------
    max_tokens_per_request:
        Hard limit on tokens (prompt + max_output) for a single request.
        Requests exceeding this are rejected with HTTP 429.
    max_tokens_per_minute:
        Rolling 60-second window token budget.  ``None`` disables this check.
    max_tokens_total:
        Lifetime token budget for this proxy session.  ``None`` = unlimited.
    upstream_url:
        The real API endpoint to forward allowed requests to.
    upstream_api_key:
        API key to inject into forwarded requests.
    block_on_budget_exceeded:
        If ``True`` (default), return 429 when budget is exceeded.
        If ``False``, log a warning but forward the request anyway.
    """

    max_tokens_per_request: int = 4096
    max_tokens_per_minute: Optional[int] = None
    max_tokens_total: Optional[int] = None
    upstream_url: str = "https://api.openai.com/v1"
    upstream_api_key: str = ""
    block_on_budget_exceeded: bool = True


@dataclass
class RequestRecord:
    """A record of a single proxied request."""

    timestamp: float
    prompt_tokens: int
    max_output_tokens: int
    total_tokens: int
    blocked: bool
    path: str


class BudgetTracker:
    """Thread-safe tracker for token usage across requests.

    Parameters
    ----------
    config:
        The :class:`BudgetConfig` to enforce.
    """

    def __init__(self, config: BudgetConfig) -> None:
        self.config  = config
        self._lock   = threading.Lock()
        self._total  = 0
        self._history: list[RequestRecord] = []

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def check_and_record(
        self,
        prompt_tokens: int,
        max_output_tokens: int,
        path: str = "/",
    ) -> tuple[bool, str]:
        """Decide whether to allow a request and record it.

        Parameters
        ----------
        prompt_tokens:
            Estimated tokens in the prompt.
        max_output_tokens:
            Requested ``max_tokens`` from the request body.
        path:
            Request path (for logging).

        Returns
        -------
        tuple[bool, str]
            ``(allowed, reason)`` — if ``allowed`` is ``False``, *reason*
            explains why the request was blocked.
        """
        total = prompt_tokens + max_output_tokens

        with self._lock:
            # 1. Per-request limit
            if total > self.config.max_tokens_per_request:
                reason = (
                    f"Request would use {total} tokens, "
                    f"exceeding per-request limit of {self.config.max_tokens_per_request}."
                )
                self._record(prompt_tokens, max_output_tokens, total, blocked=True, path=path)
                return not self.config.block_on_budget_exceeded, reason

            # 2. Per-minute rolling window
            if self.config.max_tokens_per_minute is not None:
                window_tokens = self._tokens_in_last_minute()
                if window_tokens + total > self.config.max_tokens_per_minute:
                    reason = (
                        f"Rate limit: {window_tokens} tokens used in the last 60s, "
                        f"adding {total} would exceed {self.config.max_tokens_per_minute}/min."
                    )
                    self._record(prompt_tokens, max_output_tokens, total, blocked=True, path=path)
                    return not self.config.block_on_budget_exceeded, reason

            # 3. Total session budget
            if self.config.max_tokens_total is not None:
                if self._total + total > self.config.max_tokens_total:
                    reason = (
                        f"Session budget exhausted: {self._total} used, "
                        f"limit is {self.config.max_tokens_total}."
                    )
                    self._record(prompt_tokens, max_output_tokens, total, blocked=True, path=path)
                    return not self.config.block_on_budget_exceeded, reason

            # Allowed
            self._total += total
            self._record(prompt_tokens, max_output_tokens, total, blocked=False, path=path)
            return True, "ok"

    @property
    def total_tokens_used(self) -> int:
        """Total tokens consumed across all allowed requests."""
        with self._lock:
            return self._total

    @property
    def request_count(self) -> int:
        """Total number of requests seen (allowed + blocked)."""
        with self._lock:
            return len(self._history)

    @property
    def blocked_count(self) -> int:
        """Number of requests that were blocked."""
        with self._lock:
            return sum(1 for r in self._history if r.blocked)

    def stats(self) -> Dict:
        """Return a snapshot of current usage statistics."""
        with self._lock:
            return {
                "total_tokens_used":    self._total,
                "request_count":        len(self._history),
                "blocked_count":        sum(1 for r in self._history if r.blocked),
                "tokens_last_minute":   self._tokens_in_last_minute(),
                "budget_remaining":     (
                    self.config.max_tokens_total - self._total
                    if self.config.max_tokens_total is not None
                    else None
                ),
            }

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _record(
        self,
        prompt_tokens: int,
        max_output_tokens: int,
        total: int,
        blocked: bool,
        path: str,
    ) -> None:
        self._history.append(RequestRecord(
            timestamp=time.time(),
            prompt_tokens=prompt_tokens,
            max_output_tokens=max_output_tokens,
            total_tokens=total,
            blocked=blocked,
            path=path,
        ))

    def _tokens_in_last_minute(self) -> int:
        """Sum tokens from requests in the last 60 seconds (caller holds lock)."""
        cutoff = time.time() - 60.0
        return sum(
            r.total_tokens
            for r in self._history
            if r.timestamp >= cutoff and not r.blocked
        )
