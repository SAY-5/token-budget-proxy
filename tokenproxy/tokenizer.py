"""
Token counting utilities.

We use a simple word-based approximation that does not require any
external tokenizer library.  The approximation follows the commonly
cited rule of thumb: 1 token ≈ 0.75 words (or ~4 characters).

For production use, swap :func:`count_tokens` with a call to
``tiktoken`` or the model provider's counting endpoint.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Union


# Approximate characters per token for common LLM tokenizers.
# GPT-4 / GPT-3.5 average ~4 chars/token on English text.
_CHARS_PER_TOKEN = 4.0


def count_tokens_approx(text: str) -> int:
    """Estimate the number of tokens in *text* using a character heuristic.

    Parameters
    ----------
    text:
        Input string to count tokens for.

    Returns
    -------
    int
        Estimated token count (always >= 1 for non-empty strings).
    """
    if not text:
        return 0
    return max(1, int(len(text) / _CHARS_PER_TOKEN))


def count_request_tokens(body: Dict[str, Any]) -> int:
    """Count the estimated tokens in an OpenAI-compatible chat request body.

    Handles both ``/chat/completions`` (messages list) and
    ``/completions`` (prompt string) formats.

    Parameters
    ----------
    body:
        Parsed JSON request body dict.

    Returns
    -------
    int
        Estimated total prompt token count.
    """
    # Chat completions format: {"messages": [{"role": ..., "content": ...}]}
    messages = body.get("messages")
    if isinstance(messages, list):
        total = 0
        for msg in messages:
            content = msg.get("content", "")
            if isinstance(content, str):
                total += count_tokens_approx(content)
            elif isinstance(content, list):
                # Multi-modal content blocks
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        total += count_tokens_approx(block.get("text", ""))
        # Add ~4 tokens per message for role/formatting overhead
        total += len(messages) * 4
        return total

    # Legacy completions format: {"prompt": "..."}
    prompt = body.get("prompt", "")
    if isinstance(prompt, str):
        return count_tokens_approx(prompt)
    if isinstance(prompt, list):
        return sum(count_tokens_approx(str(p)) for p in prompt)

    return 0


def extract_max_tokens(body: Dict[str, Any]) -> int:
    """Extract the ``max_tokens`` / ``max_completion_tokens`` field.

    Parameters
    ----------
    body:
        Parsed JSON request body.

    Returns
    -------
    int
        Requested max output tokens, or 0 if not specified.
    """
    return int(
        body.get("max_tokens")
        or body.get("max_completion_tokens")
        or 0
    )
