"""HTTP acquisition with DNS pinning and explicit source trust policies.

Untrusted destinations require HTTPS, port 443, an exact hostname allowlist,
and globally routable DNS answers. Operator-configured sources may target
private infrastructure, but their resolved addresses are still pinned for
the connection. Redirects are same-origin only and every hop is revalidated.
"""
from __future__ import annotations

from collections.abc import Callable
import http.client
import ipaddress
import socket
import ssl
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.request import (
    HTTPHandler,
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)


class DestinationPolicyError(ValueError):
    """A destination is malformed or outside the caller's trust policy."""


@dataclass(frozen=True, slots=True)
class PinnedDestination:
    scheme: str
    hostname: str
    port: int
    address: str


def _normalized_host(host: str) -> str:
    if not isinstance(host, str) or not host:
        raise DestinationPolicyError("API destination requires a hostname.")
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        pass
    else:
        raise DestinationPolicyError("API destination must use an allowlisted hostname.")
    try:
        result = host.rstrip(".").encode("idna").decode("ascii").lower()
    except UnicodeError:
        raise DestinationPolicyError("API destination hostname is invalid.") from None
    if not result or len(result) > 253 or any(not label or len(label) > 63 for label in result.split(".")):
        raise DestinationPolicyError("API destination hostname is invalid.")
    return result


def _global_address(value: str) -> bool:
    address = ipaddress.ip_address(value.split("%", 1)[0])
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    # ``is_global`` is necessary but keep the destination contract explicit:
    # only globally routable unicast addresses are valid for untrusted sources.
    return bool(
        address.is_global
        and not address.is_private
        and not address.is_loopback
        and not address.is_link_local
        and not address.is_multicast
        and not address.is_unspecified
        and not address.is_reserved
        and not getattr(address, "is_site_local", False)
    )


class DestinationPolicy:
    """Resolve, validate, and pin a URL according to its provenance.

    ``untrusted`` is for user-supplied URLs. ``operator_configured`` is only
    selected by code paths that load a locally controlled source definition.
    Resolver injection is provided for deterministic security tests.
    """

    def __init__(self, *, trust: str = "untrusted", allowed_hosts=(), resolver=None):
        if trust not in {"untrusted", "operator_configured"}:
            raise ValueError("Unknown API source trust policy.")
        self.trust = trust
        self.resolver = resolver or socket.getaddrinfo
        try:
            self.allowed_hosts = frozenset(_normalized_host(item) for item in allowed_hosts)
        except TypeError:
            raise ValueError("API allowed_hosts must be an iterable of hostnames.") from None

    def resolve(self, url: str) -> PinnedDestination:
        try:
            parsed = urlsplit(url)
            scheme = parsed.scheme.lower()
            raw_host = parsed.hostname or ""
            try:
                host = str(ipaddress.ip_address(raw_host.strip("[]")))
            except ValueError:
                host = _normalized_host(raw_host)
            explicit_port = parsed.port
            port = explicit_port if explicit_port is not None else (443 if scheme == "https" else 80)
        except (AttributeError, UnicodeError, ValueError):
            raise DestinationPolicyError("API destination URL is malformed.") from None
        if scheme not in {"http", "https"}:
            raise DestinationPolicyError("API destination scheme must be HTTP or HTTPS.")
        if parsed.username is not None or parsed.password is not None or parsed.fragment:
            raise DestinationPolicyError("API destination cannot contain userinfo or a fragment.")
        try:
            ipaddress.ip_address(raw_host.strip("[]"))
        except ValueError:
            pass
        else:
            if self.trust == "untrusted":
                raise DestinationPolicyError("API destination must use an allowlisted hostname.")
        if not 1 <= port <= 65535:
            raise DestinationPolicyError("API destination port is invalid.")
        if self.trust == "untrusted":
            if scheme != "https" or port != 443:
                raise DestinationPolicyError("User-supplied API destinations require HTTPS on port 443.")
            if host not in self.allowed_hosts:
                raise DestinationPolicyError("API destination hostname is not allowlisted.")

        try:
            try:
                ipaddress.ip_address(host)
                answers = [(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM,
                            socket.IPPROTO_TCP, "", (host, port))]
            except ValueError:
                answers = self.resolver(host, port, type=socket.SOCK_STREAM)
        except (OSError, UnicodeError, ValueError):
            raise DestinationPolicyError("API destination hostname did not resolve safely.") from None
        addresses = []
        for answer in answers:
            sockaddr = answer[4]
            address = sockaddr[0]
            if not isinstance(address, str):
                raise DestinationPolicyError("API destination returned an invalid network address.")
            try:
                ipaddress.ip_address(address.split("%", 1)[0])
            except ValueError:
                raise DestinationPolicyError("API destination returned an invalid network address.") from None
            addresses.append(address)
        if not addresses:
            raise DestinationPolicyError("API destination hostname returned no addresses.")
        # Reject mixed answer sets; choosing one address from a mixed set can
        # make behavior dependent on resolver ordering and invite rebinding.
        if any(_global_address(address) for address in addresses) and not all(
            _global_address(address) for address in addresses
        ):
            raise DestinationPolicyError("API destination has mixed public and non-public DNS answers.")
        if self.trust == "untrusted" and not all(_global_address(address) for address in addresses):
            raise DestinationPolicyError("API destination resolves to a non-public network address.")
        return PinnedDestination(scheme, host, port, addresses[0])


class _PinnedHTTPConnection(http.client.HTTPConnection):
    source_address: tuple[str, int] | None
    _tunnel_host: str | None
    _tunnel: Callable[[], None]

    def __init__(self, host, destination: PinnedDestination, **kwargs):
        super().__init__(host, **kwargs)
        self._destination = destination

    def connect(self):
        self.sock = socket.create_connection(
            (self._destination.address, self._destination.port),
            self.timeout,
            self.source_address,
        )
        if self._tunnel_host:
            self._tunnel()


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    source_address: tuple[str, int] | None
    _tunnel_host: str | None
    _tunnel: Callable[[], None]
    _context: ssl.SSLContext

    def __init__(self, host, destination: PinnedDestination, **kwargs):
        kwargs.setdefault("context", ssl.create_default_context())
        super().__init__(host, **kwargs)
        self._destination = destination

    def connect(self):
        sock = socket.create_connection(
            (self._destination.address, self._destination.port),
            self.timeout,
            self.source_address,
        )
        if self._tunnel_host:
            self.sock = sock
            self._tunnel()
            sock = self.sock
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class _PinnedHTTPHandler(HTTPHandler):
    def __init__(self, policy: DestinationPolicy):
        super().__init__()
        self.policy = policy

    def http_open(self, request):
        destination = self.policy.resolve(request.full_url)
        return self.do_open(
            lambda host, **kwargs: _PinnedHTTPConnection(host, destination, **kwargs),
            request,
        )


class _PinnedHTTPSHandler(HTTPSHandler):
    _context: ssl.SSLContext

    def __init__(self, policy: DestinationPolicy):
        super().__init__(context=ssl.create_default_context())
        self.policy = policy

    def https_open(self, request):
        destination = self.policy.resolve(request.full_url)
        return self.do_open(
            lambda host, **kwargs: _PinnedHTTPSConnection(
                host, destination, **kwargs
            ),
            request,
            context=self._context,
        )


class _SameOriginRedirectHandler(HTTPRedirectHandler):
    max_redirections = 5
    max_repeats = 5

    @staticmethod
    def _origin(url):
        try:
            parsed = urlsplit(url)
            if parsed.username is not None or parsed.password is not None or parsed.fragment:
                return None
            raw_host = parsed.hostname or ""
            try:
                host = str(ipaddress.ip_address(raw_host.strip("[]")))
            except ValueError:
                host = _normalized_host(raw_host)
            scheme = parsed.scheme.lower()
            explicit_port = parsed.port
            port = explicit_port if explicit_port is not None else (443 if scheme == "https" else 80)
            return scheme, host, port
        except (UnicodeError, ValueError):
            return None

    def redirect_request(self, request, fp, code, message, headers, new_url):
        old_origin = self._origin(request.full_url)
        new_origin = self._origin(new_url)
        if old_origin is None or new_origin != old_origin:
            raise DestinationPolicyError("API redirect must remain on the original origin.")
        return super().redirect_request(request, fp, code, message, headers, new_url)


def safe_urlopen(request: Request, *, timeout: float, policy: DestinationPolicy):
    """Open a request with proxies disabled and the validated IP pinned.

    TLS certificate and hostname verification remain enabled. The hostname is
    retained for HTTP Host and TLS SNI while the socket connects to the
    validated numeric address, avoiding a second DNS lookup at connect time.
    """
    opener = build_opener(
        ProxyHandler({}),
        _SameOriginRedirectHandler(),
        _PinnedHTTPHandler(policy),
        _PinnedHTTPSHandler(policy),
    )
    return opener.open(request, timeout=timeout)
