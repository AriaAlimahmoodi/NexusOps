"""Process-local accounting for temporary dataset staging bytes."""
from threading import Lock

from tools.adapters.base import MAX_SOURCE_BYTES

MAX_TEMPORARY_BYTES = 2 * MAX_SOURCE_BYTES
_lock = Lock()
_used = 0


def reserve(size: int) -> None:
    global _used
    if size < 0:
        raise ValueError("Temporary storage reservation must be nonnegative.")
    with _lock:
        if _used + size > MAX_TEMPORARY_BYTES:
            raise ValueError("Temporary staging storage is full; retry after existing drafts expire.")
        _used += size


def release(size: int) -> None:
    global _used
    if size <= 0:
        return
    with _lock:
        if size > _used:
            raise RuntimeError("Temporary storage accounting underflow.")
        _used -= size


def usage() -> int:
    with _lock:
        return _used
