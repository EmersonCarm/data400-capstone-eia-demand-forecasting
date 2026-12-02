"""Cache public 2017 to 2025 study sources and publish a checksum manifest.

Command-line wrapper. The code lives in the ``capstone`` package (capstone/sources.py),
so the same functions can be called from a notebook.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone.sources import cli_pull_monthly_sources

if __name__ == "__main__":
    cli_pull_monthly_sources()
