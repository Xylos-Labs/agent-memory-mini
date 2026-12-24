"""Role-based bearer tokens for the HTTP server.

Three roles, weakest first: ``read`` (GET endpoints), ``write``
(read plus POST /remember) and ``admin`` (write plus anything added
later). The single legacy token (``--token`` / ``AGENT_MEMORY_TOKEN``)
keeps working exactly as before and counts as ``admin``, so existing
setups are unchanged.

Extra tokens come from ``AGENT_MEMORY_TOKENS`` as comma-separated
``token:role`` pairs, for example::

    AGENT_MEMORY_TOKENS="reader-token:read,writer-token:write"

Tokens must not contain a comma or a colon. An unknown role or a
malformed pair raises ValueError at startup instead of silently
granting or denying access.
"""

from __future__ import annotations

import secrets

TOKENS_ENV = "AGENT_MEMORY_TOKENS"
ROLES = ("read", "write", "admin")
_ROLE_RANK = {role: rank for rank, role in enumerate(ROLES)}


def parse_tokens(spec: str | None) -> dict[str, str]:
    """Parse an ``AGENT_MEMORY_TOKENS`` value into {token: role}."""
    tokens: dict[str, str] = {}
    if not spec:
        return tokens
    for raw_pair in spec.split(","):
        pair = raw_pair.strip()
        if not pair:
            continue
        token, sep, role = pair.rpartition(":")
        token = token.strip()
        role = role.strip().lower()
        if not sep or not token or role not in _ROLE_RANK:
            raise ValueError(
                f"invalid {TOKENS_ENV} entry {pair!r}: expected token:role "
                f"with role one of {', '.join(ROLES)}"
            )
        tokens[token] = role
    return tokens


class TokenAuth:
    """Maps bearer tokens to roles; checks a minimum required role."""

    def __init__(self, token: str | None = None, tokens: dict[str, str] | None = None):
        self._tokens: dict[str, str] = {}
        if token:
            self._tokens[token] = "admin"
        for extra, role in (tokens or {}).items():
            if role not in _ROLE_RANK:
                raise ValueError(f"unknown role {role!r}: expected one of {', '.join(ROLES)}")
            if extra:
                self._tokens[extra] = role

    def role_for(self, header: str) -> str | None:
        """Return the role for an Authorization header, or None.

        Every configured token is compared in constant time and the
        loop never exits early on a match, so timing does not reveal
        which token (if any) matched.
        """
        if not header.startswith("Bearer "):
            return None
        presented = header[len("Bearer ") :]
        matched: str | None = None
        for token, role in self._tokens.items():
            if secrets.compare_digest(presented, token):
                matched = role
        return matched

    def allows(self, header: str, required: str) -> str | None:
        """Return the caller's role when it meets `required`, else None.

        Callers distinguish "no/invalid token" (401) from "valid token,
        role too weak" (403) by checking role_for() first.
        """
        role = self.role_for(header)
        if role is None or _ROLE_RANK[role] < _ROLE_RANK[required]:
            return None
        return role
