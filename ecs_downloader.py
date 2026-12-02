#!/usr/bin/env python3
"""Run the ECS candidate document downloader from a checkout."""

import os
import sys

from halafnama.cli import main

if __name__ == "__main__":
    if sys.platform == "win32" and not sys.stdout.isatty():
        # Keep Bangla paths intact when a preview is redirected to a file.
        if "PYTHONIOENCODING" not in os.environ:
            sys.stdout.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(errors="backslashreplace")
    raise SystemExit(main())
