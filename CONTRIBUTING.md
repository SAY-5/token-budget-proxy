# Contributing to token-budget-proxy

Thank you for your interest in contributing. This document explains how to get started.

## Development setup

```bash
git clone https://github.com/jishanahmed-shaikh/token-budget-proxy.git
cd token-budget-proxy
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

## Running tests

```bash
pytest
```

All tests are unit tests — no network access or running proxy required.

## Code style

- Follow PEP 8
- Add docstrings to all public functions and classes (Google style)
- Keep the server handler lean — business logic belongs in `budget.py` and `tokenizer.py`
- No external runtime dependencies — stdlib only

## Good first issues

Check the [issue tracker](https://github.com/jishanahmed-shaikh/token-budget-proxy/issues) for issues labelled `good first issue`. Some ideas:

- **Add a `/stats` endpoint** — return current budget usage as JSON via GET
- **Add `tiktoken` support** — optional exact token counting when `tiktoken` is installed
- **Add a `--log-file` flag** — write request logs to a file
- **Add response token tracking** — parse the response body and count output tokens too
- **Add a `--config-file` flag** — load budget config from a YAML/JSON file

## Pull request checklist

- [ ] Tests pass (`pytest`)
- [ ] New behaviour has tests
- [ ] Docstrings updated
- [ ] No new runtime dependencies added
