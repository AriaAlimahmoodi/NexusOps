"""Compatibility import for the tools.runtime.config module."""
import sys

from tools.runtime import config as _implementation

sys.modules[__name__] = _implementation
