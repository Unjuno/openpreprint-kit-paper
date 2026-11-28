"""Small helpers for tests whose setup depends on Windows optional privileges."""
from __future__ import annotations

import os
from pathlib import Path
import unittest


def create_symlink_or_skip(case: unittest.TestCase, link: Path, target: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except OSError as exc:
        if os.name == 'nt' and getattr(exc, 'winerror', None) == 1314:
            case.skipTest('Windows symlink creation privilege is unavailable (WinError 1314)')
        raise
