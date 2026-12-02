"""Build a monthly Dominion Virginia residential dataset from local EIA-861M workbooks.

Command-line wrapper. The code lives in the ``capstone`` package (capstone/prices.py),
so the same functions can be called from a notebook.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone.prices import cli_build_dominion_prices

if __name__ == "__main__":
    cli_build_dominion_prices()
