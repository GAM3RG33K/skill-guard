"""Test helpers that behave the same on macOS, Linux and Windows."""

import os
import unittest

WINDOWS = os.name == "nt"


def put(path, text):
    """Write exact bytes. Path.write_text changes line endings on Windows."""
    path.write_bytes(text.encode())


def link_folder(path, target):
    """A symlink, or a junction on Windows, where it needs no administrator rights."""
    if WINDOWS:
        import _winapi
        _winapi.CreateJunction(str(target), str(path))
    else:
        path.symlink_to(target, target_is_directory=True)


def link_file(path, target):
    try:
        path.symlink_to(target)
    except OSError as error:
        raise unittest.SkipTest(f"File links are not available: {error}")
