"""Compatibility import for the tools.agent.memory module."""
import sys

from tools.agent import memory as _implementation

sys.modules[__name__] = _implementation
