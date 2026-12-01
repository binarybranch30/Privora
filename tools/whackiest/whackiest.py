#!/usr/bin/env python3
"""wHACKiest: commit classification hooks and a project-aware README generator. Run with --help."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from whackiest.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
