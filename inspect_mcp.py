"""Compatibility entry point for the MCP inspection diagnostic."""
import asyncio

from scripts.diagnostics.inspect_mcp import main

if __name__ == "__main__":
    asyncio.run(main())
