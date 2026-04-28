"""Tests for the token counting utilities."""

import pytest
from tokenproxy.tokenizer import (
    count_tokens_approx,
    count_request_tokens,
    extract_max_tokens,
)


class TestCountTokensApprox:
    def test_empty_string_returns_zero(self):
        assert count_tokens_approx("") == 0

    def test_short_string_returns_at_least_one(self):
        assert count_tokens_approx("hi") >= 1

    def test_longer_string_returns_more_tokens(self):
        short = count_tokens_approx("hello")
        long  = count_tokens_approx("hello " * 100)
        assert long > short

    def test_returns_integer(self):
        result = count_tokens_approx("some text here")
        assert isinstance(result, int)


class TestCountRequestTokens:
    def test_chat_completions_format(self):
        body = {
            "messages": [
                {"role": "system",    "content": "You are a helpful assistant."},
                {"role": "user",      "content": "What is the capital of France?"},
            ]
        }
        tokens = count_request_tokens(body)
        assert tokens > 0

    def test_legacy_completions_format(self):
        body = {"prompt": "Translate this to French: Hello world"}
        tokens = count_request_tokens(body)
        assert tokens > 0

    def test_empty_body_returns_zero(self):
        assert count_request_tokens({}) == 0

    def test_empty_messages_list(self):
        assert count_request_tokens({"messages": []}) == 0

    def test_longer_messages_return_more_tokens(self):
        short_body = {"messages": [{"role": "user", "content": "Hi"}]}
        long_body  = {"messages": [{"role": "user", "content": "Hi " * 200}]}
        assert count_request_tokens(long_body) > count_request_tokens(short_body)

    def test_multiple_messages_accumulate(self):
        one_msg  = {"messages": [{"role": "user", "content": "Hello world"}]}
        two_msgs = {"messages": [
            {"role": "user",      "content": "Hello world"},
            {"role": "assistant", "content": "Hello world"},
        ]}
        assert count_request_tokens(two_msgs) > count_request_tokens(one_msg)


class TestExtractMaxTokens:
    def test_max_tokens_field(self):
        assert extract_max_tokens({"max_tokens": 512}) == 512

    def test_max_completion_tokens_field(self):
        assert extract_max_tokens({"max_completion_tokens": 1024}) == 1024

    def test_missing_field_returns_zero(self):
        assert extract_max_tokens({}) == 0

    def test_none_value_returns_zero(self):
        assert extract_max_tokens({"max_tokens": None}) == 0
