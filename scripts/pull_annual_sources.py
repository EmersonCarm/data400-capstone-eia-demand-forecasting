"""Cache annual EIA survey sources and the verified Dominion data-center presentation.

Command-line wrapper. The code lives in the ``capstone`` package (capstone/sources.py),
so the same functions can be called from a notebook.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone.sources import cli_pull_annual_sources

if __name__ == "__main__":
    cli_pull_annual_sources()
