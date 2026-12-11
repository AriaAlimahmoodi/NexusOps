"""Provision only the alias reads required by the operational chat MCP user."""
ROLE = "nexusops_mcp_operational_chat_reader"
USER = "nexusops_mcp_reader"
ALIASES = ["job_postings_synthetic_iran_ce", "student_outcomes_synthetic_iran_ce"]


def provision(client):
    expected = {"indices": [{"names": ALIASES, "privileges": ["read", "view_index_metadata"]}]}
    existing = client.options(ignore_status=404).security.get_role(name=ROLE)
    if existing.meta.status == 200 and existing.body[ROLE]["indices"] != [{
        **expected["indices"][0], "allow_restricted_indices": False,
    }]:
        raise RuntimeError("Unexpected existing operational role")
    users = client.security.get_user(username=USER).body
    for user, data in users.items():
        if user != USER and ROLE in data["roles"]:
            raise RuntimeError("Operational role is already shared")
    current = users[USER]["roles"]
    client.security.put_role(name=ROLE, **expected)
    if ROLE not in current:
        client.security.put_user(username=USER, roles=[*current, ROLE])


if __name__ == "__main__":
    from config import get_elasticsearch_client

    with get_elasticsearch_client() as client:
        provision(client)
