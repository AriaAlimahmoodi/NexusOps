"""Resolve explicit HTTPS node addresses for Elasticsearch clients."""
import os
from urllib.parse import urlsplit


def elasticsearch_hosts(default_url: str, *, verify_certs: bool) -> str | list[str]:
    value = os.getenv("ELASTICSEARCH_HOSTS")
    if value is None:
        return default_url

    if not verify_certs:
        raise ValueError("ELASTICSEARCH_HOSTS requires ELASTICSEARCH_VERIFY_CERTS=true.")

    hosts = [host.strip() for host in value.split(",")]
    seen = set()
    for host in hosts:
        try:
            url = urlsplit(host)
            port = url.port
        except ValueError:
            raise ValueError("ELASTICSEARCH_HOSTS contains an invalid HTTPS node address.") from None

        if (url.scheme != "https" or not url.hostname or url.username is not None
                or url.password is not None or url.path not in ("", "/")
                or "?" in host or "#" in host or port == 0
                or any(char.isspace() for char in host)):
            raise ValueError("ELASTICSEARCH_HOSTS must contain HTTPS node addresses only.")

        endpoint = (url.hostname, port or 443)
        if endpoint in seen:
            raise ValueError("ELASTICSEARCH_HOSTS contains a duplicate node address.")
        seen.add(endpoint)

    return hosts
