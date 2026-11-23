"""Server-side conversation memory and rate limiting.

The browser never sends history back, so a user cannot forge earlier "tool
results". A session is bound to the token that created it by a keyed hash; the
token itself is never stored. A session id alone is useless to anyone else.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from fusion_agent.llm import Message
from fusion_agent.tools import PendingAction


@dataclass
class PendingEntry:
    id: str
    action: PendingAction
    expires_at: float


@dataclass
class Session:
    id: str
    owner: str
    history: list[Message] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    last_used: float = 0.0
    pending: PendingEntry | None = None


class SessionStore:
    def __init__(self, *, ttl_seconds: float = 1800, max_sessions: int = 500,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl = ttl_seconds
        self._max = max_sessions
        self._clock = clock
        self._secret = os.urandom(32)  # per process: sessions don't survive a restart
        self._sessions: dict[str, Session] = {}
        self._guard = threading.Lock()

    def owner_of(self, token: str) -> str:
        return hmac.new(self._secret, token.encode(), hashlib.sha256).hexdigest()

    def get_or_create(self, session_id: str | None, owner: str) -> Session:
        now = self._clock()
        with self._guard:
            self._purge(now)
            existing = self._sessions.get(session_id or "")
            # A wrong owner is treated exactly like an unknown id: no hint it exists.
            if existing and hmac.compare_digest(existing.owner, owner):
                existing.last_used = now
                return existing
            while len(self._sessions) >= self._max:
                oldest = min(self._sessions.values(), key=lambda s: s.last_used)
                del self._sessions[oldest.id]
            created = Session(id=secrets.token_urlsafe(24), owner=owner, last_used=now)
            self._sessions[created.id] = created
            return created

    def set_pending(self, session: Session, action: PendingAction,
                    ttl_seconds: float = 300) -> PendingEntry:
        """Replaces any earlier proposal: only the latest one can be confirmed."""
        entry = PendingEntry(secrets.token_hex(8), action, self._clock() + ttl_seconds)
        session.pending = entry
        return entry

    def take_pending(self, session: Session, action_id: str) -> PendingAction | None:
        """Single use: the entry is removed whether or not it is still valid."""
        entry, session.pending = session.pending, None
        if (entry is None or not hmac.compare_digest(entry.id, action_id)
                or self._clock() > entry.expires_at):
            return None
        return entry.action

    def find(self, session_id: str | None, owner: str) -> Session | None:
        with self._guard:
            self._purge(self._clock())
            found = self._sessions.get(session_id or "")
            if found and hmac.compare_digest(found.owner, owner):
                found.last_used = self._clock()
                return found
            return None

    def drop(self, session_id: str, owner: str) -> bool:
        with self._guard:
            found = self._sessions.get(session_id)
            if found and hmac.compare_digest(found.owner, owner):
                del self._sessions[session_id]
                return True
            return False

    def _purge(self, now: float) -> None:
        stale = [k for k, s in self._sessions.items() if now - s.last_used > self._ttl]
        for key in stale:
            del self._sessions[key]

    def __len__(self) -> int:
        return len(self._sessions)


class RateLimiter:
    """Sliding window per caller: `limit` requests per `window` seconds."""

    def __init__(self, limit: int = 20, window_seconds: float = 60,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._guard = threading.Lock()

    def check(self, key: str) -> float:
        """0 if allowed (and counted); otherwise seconds until the next slot."""
        now = self._clock()
        with self._guard:
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= self._window:
                hits.popleft()
            if len(hits) >= self._limit:
                return max(self._window - (now - hits[0]), 1.0)
            hits.append(now)
            if len(self._hits) > 5000:  # bound memory
                self._hits = {k: v for k, v in self._hits.items() if v}
            return 0.0
