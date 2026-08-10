"""What a failure is allowed to tell the client.

Both backends deliberately surface real error text rather than a hardcoded
"something went wrong" -- a generic string sends users hunting through logs for
a problem the response already knew about (a wrong model name, an expired key,
an unreachable Ollama). That decision stands. What it needs is a boundary.

The distinction drawn here is between a failure the *user* can act on and one
that only describes our infrastructure:

    provider/LLM errors  -> forwarded (verified: Groq's 401 says
                            "Invalid API Key", it does not echo the key)
    everything else      -> replaced with a generic sentence

The second case is the one that matters. ``except Exception`` in a route also
catches PostgreSQL failures, and psycopg spells those out as
``connection to server at "127.0.0.1", port 5432 failed: FATAL: password
authentication failed for user "postgres"`` -- host, port, and database user,
handed to whoever asked. No password, but no reason to publish the rest either.

Full detail always goes to the server log. Nothing is hidden from the operator;
it just stops being part of the HTTP response.
"""
from __future__ import annotations

import re

# Applied to whatever survives the classification below. Belt-and-braces: the
# provider errors we forward have been checked and carry no credentials, but a
# future provider (or a proxy in front of one) could echo a connection string
# or a key back in its error body, and this is the last point before it reaches
# a client.
_REDACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    # scheme://user:password@host -- any URL carrying inline credentials.
    (re.compile(r"\b[a-z][a-z0-9+.\-]*://[^\s:/@]+:[^\s@]+@\S+", re.IGNORECASE),
     "<redacted-connection-string>"),
    # Common API-key shapes (Groq gsk_, OpenAI sk-, GitHub ghp_, Slack xox*).
    (re.compile(r"\b(?:gsk_|sk-|ghp_|xox[abps]-)[A-Za-z0-9_\-]{8,}"),
     "<redacted-key>"),
)

# Modules whose exceptions describe our infrastructure rather than the user's
# request. Matched on the exception's defining module so this does not need to
# import psycopg (which the API process may not have loaded) or enumerate its
# considerable exception hierarchy.
_INFRASTRUCTURE_MODULES = ("psycopg", "sqlalchemy", "socket", "ssl", "urllib3")

_GENERIC = (
    "The backend hit an internal error. The details were written to the server "
    "log."
)


def _is_infrastructure_error(exc: BaseException) -> bool:
    module = type(exc).__module__ or ""
    if module.split(".")[0] in _INFRASTRUCTURE_MODULES:
        return True
    # OSError covers the connection-refused / DNS / timeout family regardless of
    # which library raised it, and its str() routinely names hosts and ports.
    return isinstance(exc, OSError)


def redact(text: str) -> str:
    """Strip credential-shaped substrings from an already-approved message."""
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def client_safe_message(exc: BaseException, *, limit: int = 300) -> str:
    """The part of ``exc`` a client may see.

    Callers are expected to have logged the exception with full traceback
    first -- this deliberately returns less than it was given.
    """
    if _is_infrastructure_error(exc):
        return _GENERIC
    return redact(str(exc))[:limit]
