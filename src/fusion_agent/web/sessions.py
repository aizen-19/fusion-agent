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
from typing import Any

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

    def drop_owner(self, owner: str) -> int:
        """Forget every conversation of one token, for example when Fusion says it is dead."""
        with self._guard:
            doomed = [k for k, s in self._sessions.items() if hmac.compare_digest(s.owner, owner)]
            for key in doomed:
                del self._sessions[key]
            return len(doomed)

    def _purge(self, now: float) -> None:
        stale = [k for k, s in self._sessions.items() if now - s.last_used > self._ttl]
        for key in stale:
            del self._sessions[key]

    def __len__(self) -> int:
        return len(self._sessions)


class RateLimiter:
    """Sliding window per caller: `limit` requests per `window` seconds.

    Idle keys are swept on a timer, not on every call, and the table has a hard size cap:
    when it is full the least recently active callers are forgotten first."""

    def __init__(self, limit: int = 20, window_seconds: float = 60,
                 clock: Callable[[], float] = time.monotonic, max_keys: int = 5000) -> None:
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._max_keys = max_keys
        self._hits: dict[str, deque[float]] = {}
        self._swept_at = clock()
        self._guard = threading.Lock()

    def check(self, key: str) -> float:
        """0 if allowed (and counted); otherwise seconds until the next slot."""
        with self._guard:
            now = self._clock()
            wait = self._wait(key, now)
            if wait:
                return wait
            self._record(key, now)
            return 0.0

    def blocked(self, key: str) -> float:
        """Seconds until `key` may try again, without counting a new hit."""
        with self._guard:
            return self._wait(key, self._clock())

    def hit(self, key: str) -> None:
        """Count one event for `key` (used for failures only)."""
        with self._guard:
            self._record(key, self._clock())

    def __len__(self) -> int:
        return len(self._hits)

    def _wait(self, key: str, now: float) -> float:
        hits = self._hits.get(key)
        if hits is None:
            return 0.0
        while hits and now - hits[0] >= self._window:
            hits.popleft()
        if not hits:
            del self._hits[key]
            return 0.0
        if len(hits) >= self._limit:
            return max(self._window - (now - hits[0]), 1.0)
        return 0.0

    def _record(self, key: str, now: float) -> None:
        self._sweep(now)
        self._hits.setdefault(key, deque()).append(now)

    def _sweep(self, now: float) -> None:
        if now - self._swept_at >= self._window:
            self._swept_at = now
            self._hits = {k: v for k, v in self._hits.items() if v and now - v[-1] < self._window}
        if len(self._hits) >= self._max_keys:
            keep = sorted(self._hits.items(), key=lambda kv: kv[1][-1] if kv[1] else 0.0,
                          reverse=True)[: self._max_keys // 2]
            self._hits = dict(keep)


class VerifiedCache:
    """Remembers for a short time that Fusion accepted a token, so each question does not cost
    an extra ERP call. Bounded; entries expire."""

    def __init__(self, ttl_seconds: float = 60, max_entries: int = 5000,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl = ttl_seconds
        self._max = max_entries
        self._clock = clock
        self._seen: dict[str, float] = {}
        self._guard = threading.Lock()

    def fresh(self, owner: str) -> bool:
        with self._guard:
            at = self._seen.get(owner)
            return at is not None and self._clock() - at < self._ttl

    def mark(self, owner: str) -> None:
        with self._guard:
            now = self._clock()
            if len(self._seen) >= self._max:
                self._seen = {k: v for k, v in self._seen.items() if now - v < self._ttl}
                if len(self._seen) >= self._max:
                    self._seen.clear()
            self._seen[owner] = now

    def forget(self, owner: str) -> None:
        with self._guard:
            self._seen.pop(owner, None)


class ConcurrencyGate:
    """At most `limit` questions in progress. Excess ones are refused at once, not queued,
    so a burst cannot tie up every worker thread (and the health check) behind slow models."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._active = 0
        self._guard = threading.Lock()

    def try_enter(self) -> bool:
        with self._guard:
            if self._active >= self._limit:
                return False
            self._active += 1
            return True

    def leave(self) -> None:
        with self._guard:
            self._active = max(self._active - 1, 0)

    @property
    def active(self) -> int:
        return self._active


class ResultCache:
    """A few seconds of memory for one person's finished answer, so repeated clicks do not
    send the same dozen reads to Fusion again. Keyed by owner, bounded, expires quickly."""

    def __init__(self, ttl_seconds: float = 30, max_entries: int = 1000,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl = ttl_seconds
        self._max = max_entries
        self._clock = clock
        self._items: dict[str, tuple[float, dict[str, Any]]] = {}
        self._guard = threading.Lock()

    def get(self, owner: str) -> dict[str, Any] | None:
        with self._guard:
            entry = self._items.get(owner)
            if entry is None or self._clock() - entry[0] >= self._ttl:
                self._items.pop(owner, None)
                return None
            return entry[1]

    def put(self, owner: str, value: dict[str, Any]) -> None:
        with self._guard:
            now = self._clock()
            if len(self._items) >= self._max:
                self._items = {k: v for k, v in self._items.items() if now - v[0] < self._ttl}
                if len(self._items) >= self._max:
                    self._items.clear()
            self._items[owner] = (now, value)

    def drop(self, owner: str) -> None:
        with self._guard:
            self._items.pop(owner, None)
