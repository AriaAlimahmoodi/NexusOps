"""One-use rendezvous for owner-authorized intake operations."""
from dataclasses import dataclass
from secrets import token_urlsafe
from threading import BoundedSemaphore, Lock
from time import monotonic
from typing import Callable
from urllib.parse import urlsplit

import httpx


class IntakeRelayUnavailable(RuntimeError):
    """The workflow did not complete the rendezvous."""


@dataclass
class _Pending:
    operation: Callable[[], object] | None
    expires: float
    completed: bool = False
    result: object = None
    error: Exception | None = None


class IntakeRelay:
    def __init__(self, webhook_url, *, transport=None, clock=monotonic):
        endpoint = urlsplit(webhook_url)
        if (endpoint.scheme not in {"http", "https"} or not endpoint.hostname
                or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment
                or not endpoint.path.startswith(("/webhook/", "/webhook-test/"))
                # The only non-loopback cleartext destination is the n8n service
                # on the private Compose network; do not permit arbitrary hosts.
                or (endpoint.scheme == "http" and endpoint.hostname not in {"localhost", "127.0.0.1", "::1", "n8n"})):
            raise ValueError("Configure a trusted intake webhook.")
        self._url = webhook_url
        self._transport = transport
        self._clock = clock
        self._lock = Lock()
        self._capacity = BoundedSemaphore(8)
        self._pending: dict[str, _Pending] = {}

    def dispatch(self, operation: Callable[[], object]):
        """Dispatch a callback that the caller has already authorized."""
        if not self._capacity.acquire(blocking=False):
            raise IntakeRelayUnavailable("Intake relay capacity reached.")
        grant = token_urlsafe(32)
        pending = _Pending(operation, self._clock() + 15)
        try:
            with self._lock:
                self._pending[grant] = pending
            try:
                with httpx.Client(timeout=httpx.Timeout(90, connect=5), transport=self._transport,
                                  follow_redirects=False, trust_env=False) as client:
                    with client.stream("POST", self._url, json={"grant": grant}) as response:
                        response.raise_for_status()
            except httpx.HTTPError:
                raise IntakeRelayUnavailable("Intake workflow unavailable.") from None
            with self._lock:
                if not pending.completed:
                    raise IntakeRelayUnavailable("Intake workflow did not complete its grant.")
                if pending.error is not None:
                    raise pending.error
                return pending.result
        finally:
            with self._lock:
                self._pending.pop(grant, None)
            self._capacity.release()

    def redeem(self, grant: str):
        with self._lock:
            pending = self._pending.get(grant)
            if pending is None or pending.operation is None or self._clock() >= pending.expires:
                raise LookupError("Unknown or expired intake grant.")
            operation = pending.operation
            pending.operation = None
        try:
            result = operation()
        except Exception as exc:
            with self._lock:
                pending.error = exc
                pending.completed = True
            raise
        else:
            with self._lock:
                pending.result = result
                pending.completed = True
            return result
