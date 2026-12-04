"""Compatibility entry point for the interactive NexusOps client."""
import asyncio
import sys

from tools.agent import llm_mcp_client as _implementation

if __name__ == "__main__":
    asyncio.run(_implementation.main())
else:
    sys.modules[__name__] = _implementation
