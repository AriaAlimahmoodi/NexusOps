"""Compatibility import for the tools.agent.llm_query_planner module."""
import sys

from tools.agent import llm_query_planner as _implementation

sys.modules[__name__] = _implementation
