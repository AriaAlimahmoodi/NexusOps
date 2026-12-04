"""Provision separate Elasticsearch accounts for local Compose services."""
import base64
import json
import os
import ssl
from urllib.request import Request, urlopen

from tools.dataset_registry import list_registered_datasets

DYNAMIC_INDEX = "nexusops_real_dynamic_datasets_v1"


def main():
    auth = base64.b64encode(
        f"elastic:{os.environ['ELASTICSEARCH_PASSWORD']}".encode()
    ).decode()
    tls = ssl.create_default_context(cafile=os.environ["ELASTICSEARCH_CA_CERTS"])
    endpoint = os.environ["ELASTICSEARCH_URL"]

    def put(path, payload):
        request = Request(
            f"{endpoint}{path}",
            data=json.dumps(payload).encode(),
            headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"},
            method="PUT",
        )
        with urlopen(request, context=tls, timeout=15):
            pass

    read_targets = sorted({
        name for profile in list_registered_datasets()
        for name in (profile["index"], profile["real_index"]) if name
    } | {"nexusops_real_fpga_evidence"})
    read = {"names": read_targets, "privileges": ["read", "view_index_metadata"]}
    for account, password_var, privileges in (
        ("nexusops_mcp_reader", "NEXUSOPS_ES_MCP_PASSWORD", [read]),
        ("nexusops_ui", "NEXUSOPS_ES_UI_PASSWORD", [
            read,
            {"names": [DYNAMIC_INDEX],
             "privileges": ["read", "create_index", "create_doc", "view_index_metadata"]},
        ]),
    ):
        put(f"/_security/role/{account}", {"indices": privileges})
        put(f"/_security/user/{account}", {
            "password": os.environ[password_var],
            "roles": [account],
        })
    print("Elasticsearch service accounts are ready.")


if __name__ == "__main__":
    main()
