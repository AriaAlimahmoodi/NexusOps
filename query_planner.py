"""Compatibility import for the tools.agent.query_planner module."""
import sys

from tools.agent import query_planner as _implementation

sys.modules[__name__] = _implementation
