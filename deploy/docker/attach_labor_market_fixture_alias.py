"""Attach the stable labor_market alias to its already-existing fixture index.

This changes aliases only; it creates, deletes, or modifies no documents or
indices. The target must be supplied explicitly from the read-only inventory.
"""
from __future__ import annotations

import argparse
import json

from config import get_elasticsearch_client


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True, help="Existing physical index name from the verified inventory")
    parser.add_argument("--alias", default="labor_market")
    args = parser.parse_args()

    client = get_elasticsearch_client()
    try:
        if not client.indices.exists(index=args.target):
            raise RuntimeError(f"Target index does not exist: {args.target}")
        try:
            response = client.indices.get_alias(name=args.alias)
            targets = sorted(response.keys())
        except Exception as exc:
            if getattr(exc, "status_code", None) != 404:
                raise
            targets = []

        if args.target in targets and len(targets) == 1:
            status = "ALIAS_ALREADY_CONFIGURED"
        elif targets:
            raise RuntimeError(
                f"Alias '{args.alias}' already points to different target(s): {targets}"
            )
        else:
            client.indices.update_aliases(actions=[{
                "add": {
                    "index": args.target,
                    "alias": args.alias,
                    "is_write_index": False,
                }
            }])
            status = "ALIAS_ATTACHED"

        verified = client.indices.get_alias(name=args.alias)
        verified_targets = sorted(verified.keys())
        if verified_targets != [args.target]:
            raise RuntimeError(f"Alias verification failed: {verified_targets}")
        print(json.dumps({
            "status": status,
            "alias": args.alias,
            "target": args.target,
            "document_changes": False,
        }, ensure_ascii=False, indent=2))
    finally:
        client.close()


if __name__ == "__main__":
    main()
