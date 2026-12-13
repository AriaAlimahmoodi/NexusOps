"""Credential-free module imports; fail-closed actual Elasticsearch clients."""
import os
import subprocess
import sys

import pytest


def test_import_without_elasticsearch_credentials():
    env = dict(os.environ)
    env.pop("ELASTICSEARCH_PASSWORD", None)
    result = subprocess.run(
        [sys.executable, "-c",
         "import dotenv; dotenv.load_dotenv = lambda: None; "
         "from tools.runtime.config import get_elasticsearch_client"],
        env=env, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("password", [None, "", " "])
def test_client_creation_rejects_missing_credentials(monkeypatch, password):
    from tools.runtime.config import get_elasticsearch_client

    if password is None:
        monkeypatch.delenv("ELASTICSEARCH_PASSWORD", raising=False)
    else:
        monkeypatch.setenv("ELASTICSEARCH_PASSWORD", password)
    def forbidden(*args, **kwargs):
        pytest.fail("Client must not be constructed without credentials")
    with pytest.raises(RuntimeError, match="ELASTICSEARCH_PASSWORD"):
        get_elasticsearch_client(client_type=forbidden)


def test_client_uses_current_credentials(monkeypatch):
    from tools.runtime.config import get_elasticsearch_client

    monkeypatch.delenv("ELASTICSEARCH_HOSTS", raising=False)
    for password in ("fixture-one", "fixture-two"):
        monkeypatch.setenv("ELASTICSEARCH_PASSWORD", password)
        client = get_elasticsearch_client(client_type=lambda *args, **kwargs: kwargs)
        assert client["basic_auth"][1] == password
