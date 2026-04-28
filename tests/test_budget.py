"""Tests for the budget tracker and configuration."""

import time
import pytest
from tokenproxy.budget import BudgetConfig, BudgetTracker


class TestBudgetConfig:
    def test_default_values(self):
        cfg = BudgetConfig()
        assert cfg.max_tokens_per_request == 4096
        assert cfg.max_tokens_per_minute is None
        assert cfg.max_tokens_total is None
        assert cfg.block_on_budget_exceeded is True

    def test_custom_values(self):
        cfg = BudgetConfig(max_tokens_per_request=1000, max_tokens_total=50000)
        assert cfg.max_tokens_per_request == 1000
        assert cfg.max_tokens_total == 50000


class TestBudgetTracker:
    def _tracker(self, **kwargs) -> BudgetTracker:
        return BudgetTracker(BudgetConfig(**kwargs))

    def test_allows_request_within_limit(self):
        tracker = self._tracker(max_tokens_per_request=1000)
        allowed, reason = tracker.check_and_record(100, 200)
        assert allowed is True
        assert reason == "ok"

    def test_blocks_request_exceeding_per_request_limit(self):
        tracker = self._tracker(max_tokens_per_request=100)
        allowed, reason = tracker.check_and_record(80, 80)  # 160 total > 100
        assert allowed is False
        assert "per-request limit" in reason

    def test_blocks_when_session_budget_exhausted(self):
        tracker = self._tracker(max_tokens_per_request=1000, max_tokens_total=500)
        tracker.check_and_record(200, 100)  # 300 used
        tracker.check_and_record(100, 50)   # 450 used
        allowed, reason = tracker.check_and_record(100, 100)  # 650 > 500
        assert allowed is False
        assert "budget exhausted" in reason

    def test_total_tokens_accumulates(self):
        tracker = self._tracker(max_tokens_per_request=10000)
        tracker.check_and_record(100, 50)
        tracker.check_and_record(200, 100)
        assert tracker.total_tokens_used == 450

    def test_blocked_requests_not_counted_in_total(self):
        tracker = self._tracker(max_tokens_per_request=100)
        tracker.check_and_record(80, 80)  # blocked
        assert tracker.total_tokens_used == 0

    def test_request_count_includes_blocked(self):
        tracker = self._tracker(max_tokens_per_request=100)
        tracker.check_and_record(10, 10)   # allowed
        tracker.check_and_record(80, 80)   # blocked
        assert tracker.request_count == 2
        assert tracker.blocked_count == 1

    def test_warn_only_mode_allows_over_budget(self):
        tracker = BudgetTracker(BudgetConfig(
            max_tokens_per_request=100,
            block_on_budget_exceeded=False,
        ))
        allowed, reason = tracker.check_and_record(80, 80)
        assert allowed is True  # warn-only: still forwards

    def test_stats_returns_dict(self):
        tracker = self._tracker()
        stats = tracker.stats()
        assert "total_tokens_used" in stats
        assert "request_count" in stats
        assert "blocked_count" in stats

    def test_per_minute_limit(self):
        tracker = self._tracker(
            max_tokens_per_request=10000,
            max_tokens_per_minute=500,
        )
        tracker.check_and_record(200, 100)  # 300 used this minute
        tracker.check_and_record(100, 50)   # 450 used this minute
        allowed, reason = tracker.check_and_record(100, 100)  # 650 > 500
        assert allowed is False
        assert "Rate limit" in reason

    def test_thread_safety(self):
        """Multiple threads should not corrupt the token counter."""
        import threading
        tracker = self._tracker(max_tokens_per_request=100000)
        errors  = []

        def worker():
            try:
                tracker.check_and_record(10, 5)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(50)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors
        assert tracker.total_tokens_used == 50 * 15
