"""Keep AppDrop's resident memory close to what it is actually using.

glibc keeps freed memory in per-thread arenas instead of returning it to the
system. AppDrop does short bursts of work on worker threads (parsing dpkg's
database, reading packages), so without these measures its resident memory
settles tens of MiB above what it holds.
"""

import ctypes
import gc

_M_ARENA_MAX = -8

try:
    _libc = ctypes.CDLL("libc.so.6")  # find_library would spawn ldconfig at startup.
    _libc.malloc_trim.argtypes = [ctypes.c_size_t]
    _libc.mallopt.argtypes = [ctypes.c_int, ctypes.c_int]
except (OSError, AttributeError):  # Not glibc (for example musl): nothing to tune.
    _libc = None


def limit_arenas(count=2):
    """Cap glibc malloc arenas. Call before any worker thread starts."""
    if _libc is not None:
        _libc.mallopt(_M_ARENA_MAX, count)


def release():
    """Collect Python garbage and hand freed heap pages back to the system."""
    gc.collect()
    if _libc is not None:
        _libc.malloc_trim(0)
