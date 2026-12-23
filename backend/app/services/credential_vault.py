from __future__ import annotations

import threading
import time
import uuid


class EvalCredentialVault:
    """Ephemeral in-process cache for per-conversation eval TMS API keys.

    Prevents writing plaintext third-party bearer keys to PostgreSQL or logs
    while allowing multi-turn `POST /api/eval/conversations/{id}/messages` calls
    to execute authenticated TMS write-backs.
    """

    def __init__(self, ttl_seconds: float = 3600.0) -> None:
        self._ttl_seconds = ttl_seconds
        self._store: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def put(self, conversation_id: uuid.UUID | str, api_key: str) -> None:
        key = api_key.strip()
        if not key:
            return
        with self._lock:
            self._evict_expired()
            self._store[str(conversation_id)] = (key, time.monotonic() + self._ttl_seconds)

    def get(self, conversation_id: uuid.UUID | str) -> str | None:
        with self._lock:
            self._evict_expired()
            entry = self._store.get(str(conversation_id))
            return entry[0] if entry else None

    def delete(self, conversation_id: uuid.UUID | str) -> None:
        with self._lock:
            self._store.pop(str(conversation_id), None)

    def _evict_expired(self) -> None:
        now = time.monotonic()
        expired = [k for k, (_, exp) in self._store.items() if exp <= now]
        for k in expired:
            self._store.pop(k, None)


_default_vault = EvalCredentialVault()


def get_eval_credential_vault() -> EvalCredentialVault:
    return _default_vault
