"""
token-budget-proxy
==================
A local HTTP proxy that sits between your code and any OpenAI-compatible
API.  It counts tokens in every request and blocks calls that would
exceed a configurable budget — preventing surprise cost overruns during
development.

Public API
----------
- :class:`ProxyServer`   — the proxy server instance
- :func:`start_proxy`    — convenience function to start the server
- :class:`BudgetConfig`  — budget and model configuration
"""

__version__ = "1.0.0"
__author__  = "Jishanahmed AR Shaikh"
__license__ = "MIT"

from tokenproxy.server import ProxyServer, start_proxy  # noqa: F401
from tokenproxy.budget import BudgetConfig              # noqa: F401
