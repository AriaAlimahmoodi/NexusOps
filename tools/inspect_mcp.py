"""Compatibility entry point for the MCP inspection diagnostic."""
import asyncio
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


from scripts.diagnostics.inspect_mcp import main

if __name__ == "__main__":
    asyncio.run(main())
