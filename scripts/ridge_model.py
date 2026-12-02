"""Ridge forecasts of Dominion VA residential prices (stages: select, forecast).

Command-line wrapper. The code lives in the ``capstone`` package (capstone/ridge.py),
so the same functions can be called from a notebook.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone.ridge import cli_ridge_model

if __name__ == "__main__":
    cli_ridge_model()
