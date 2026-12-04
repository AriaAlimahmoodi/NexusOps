"""Compatibility import for the tools.runtime.runtime_logging module."""
import sys

from tools.runtime import runtime_logging as _implementation

sys.modules[__name__] = _implementation
