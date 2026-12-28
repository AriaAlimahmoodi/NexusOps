"""Compatibility import for the tools.runtime.config module."""
import sys
from typing import TYPE_CHECKING

from tools.runtime import config as _implementation

if TYPE_CHECKING:
    from tools.runtime.config import *

sys.modules[__name__] = _implementation
