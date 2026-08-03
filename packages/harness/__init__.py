"""Tokenist durable local campaign harness.

Re-exports resolve on first use rather than at import.  The per-run transport process
imports `packages.harness.transport`, and an eager import here would pull the planner,
the analysis design matrix, and every suite generator into a subprocess that serves one
suite's tools.  That cost is paid before the MCP server can answer its first request,
and the model can answer without tools while it is still being paid.
"""
_EXPORTS = {"CampaignStore": "store", "run_id": "store", "GuardError": "planning",
            "plan": "planning", "ParsedUsage": "usage", "parse_usage": "usage"}

__all__ = sorted(_EXPORTS)


def __getattr__(name):
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module
    return getattr(import_module(f".{_EXPORTS[name]}", __name__), name)
