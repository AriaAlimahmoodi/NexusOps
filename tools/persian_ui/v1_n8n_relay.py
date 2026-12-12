"""Opt-in n8n rendezvous. n8n receives only a one-use opaque grant."""
from dataclasses import dataclass
from secrets import token_urlsafe
from threading import BoundedSemaphore, Lock
from time import monotonic
from urllib.parse import urlsplit

import httpx


class RelayUnavailable(RuntimeError):
    """The staged n8n workflow could not complete its rendezvous."""


@dataclass
class PendingTurn:
    credential: str
    question: str
    session_id: str
    redeem_until: float
    redeemed: bool = False
    result: object = None
    error: Exception | None = None


class V1N8NRelay:
    def __init__(self, service, webhook_url, *, transport=None, clock=monotonic):
        endpoint = urlsplit(webhook_url)
        if (endpoint.scheme not in {"http", "https"} or not endpoint.hostname or endpoint.username
                or endpoint.password or endpoint.query or endpoint.fragment
                or not endpoint.path.startswith("/webhook/") or endpoint.path.endswith("/chat")
                or (endpoint.scheme == "http" and endpoint.hostname not in {"localhost", "127.0.0.1", "::1"})):
            raise ValueError("Configure a dedicated trusted n8n V1 rendezvous webhook.")
        self._service = service
        self._url = webhook_url
        self._transport = transport
        self._clock = clock
        self._pending: dict[str, PendingTurn] = {}
        self._lock = Lock()
        self._capacity = BoundedSemaphore(8)

    def respond(self, credential, question, session_id):
        # Deny unauthorized traffic before it can trigger n8n. Redemption
        # authenticates again so a revocation during transit still takes effect.
        self._service.owners.authenticate(credential)
        if not self._capacity.acquire(blocking=False):
            raise OverflowError("Staging relay capacity reached.")
        grant = token_urlsafe(32)
        pending = PendingTurn(credential, question, session_id, self._clock() + 15)
        try:
            with self._lock:
                self._pending[grant] = pending
            try:
                with httpx.Client(timeout=httpx.Timeout(90, connect=5), transport=self._transport,
                                  follow_redirects=False, trust_env=False) as client:
                    # Use a streaming response because the workflow response body is unused.
                    with client.stream("POST", self._url, json={"grant": grant}) as upstream:
                        upstream.raise_for_status()
            except httpx.HTTPError:
                raise RelayUnavailable("The staged workflow is unavailable.") from None
            if pending.error is not None:
                raise pending.error
            if pending.result is None:
                raise RelayUnavailable("The staged workflow did not redeem its grant.")
            return pending.result
        finally:
            with self._lock:
                self._pending.pop(grant, None)
            self._capacity.release()

    def redeem(self, grant: str) -> None:
        with self._lock:
            pending = self._pending.get(grant)
            if pending is None or pending.redeemed or pending.redeem_until <= self._clock():
                raise LookupError("Unknown or expired staging grant.")
            pending.redeemed = True
            credential, question, session_id = pending.credential, pending.question, pending.session_id
            pending.credential = pending.question = pending.session_id = ""
        try:
            pending.result = self._service.respond(credential, question, session_id)
        except Exception as exc:
            # No assistant, data, credentials, or error detail crosses into n8n.
            pending.error = exc
