"""Deletes a folder and everything in it, even when Windows marked parts of it
read-only or system (B191, GH#249).

File Explorer sets the read-only and system attributes on a folder that holds
a desktop.ini (a custom icon or view, a sync client's status). Windows refuses
to delete such a folder, and shutil.rmtree stops on PermissionError
[WinError 5] "Access is denied". Here each path refused that way loses these
two attributes and is deleted again. Anything else (a file the game holds
open) is raised: a folder left half full must never pass for a fresh one.

The setup, its updates and the imports delete folders only through
remove_tree(). Python 3.11 to 3.14: rmtree's onexc from 3.12, onerror before.
"""
from __future__ import annotations

import os
import shutil
import sys

# FILE_ATTRIBUTE_READONLY | FILE_ATTRIBUTE_SYSTEM: what `attrib -r -s` lifts.
_BLOCKING = 0x1 | 0x4
_DIRECTORY = 0x10      # reported by GetFileAttributesW, not set by SetFileAttributesW
_NORMAL = 0x80         # valid only alone
_INVALID = 0xFFFFFFFF


def clear_attributes(path) -> bool:
    """Lift the read-only and system attributes of path (Windows only).
    True when it had one of them and they are gone."""
    if os.name != 'nt':
        return False
    import ctypes
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    get = kernel32.GetFileAttributesW
    get.argtypes, get.restype = [ctypes.c_wchar_p], ctypes.c_uint32
    put = kernel32.SetFileAttributesW
    put.argtypes, put.restype = [ctypes.c_wchar_p, ctypes.c_uint32], ctypes.c_int
    path = os.fspath(path)
    attributes = get(path)
    if attributes == _INVALID or not attributes & _BLOCKING:
        return False
    rest = attributes & ~(_BLOCKING | _DIRECTORY)
    return bool(put(path, rest or _NORMAL))


def _retry(function, path, error):
    """rmtree's error handler: a path refused for its attributes is cleared of
    them and deleted again; a path already gone is fine; anything else is raised."""
    if isinstance(error, FileNotFoundError):
        return
    if (isinstance(error, PermissionError) and function in (os.rmdir, os.unlink, os.remove)
            and clear_attributes(path)):
        function(path)
        return
    raise error


def remove_tree(path, *, best_effort: bool = False) -> bool:
    """Delete the folder path and everything in it; nothing to do if it is not
    there. True: the folder is gone. What cannot be deleted even without its
    attributes raises OSError, or with best_effort is left there and False
    returned (the caller says so in its log)."""
    path = os.fspath(path)
    if not os.path.lexists(path):
        return True
    try:
        if sys.version_info >= (3, 12):
            shutil.rmtree(path, onexc=_retry)
        else:
            shutil.rmtree(path, onerror=lambda function, name, info: _retry(function, name, info[1]))
    except OSError:
        if not best_effort:
            raise
    return not os.path.lexists(path)
