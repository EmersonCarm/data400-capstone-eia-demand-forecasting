"""Score saved price forecasts against source truth on a common monthly calendar.

Command-line wrapper. The code lives in the ``capstone`` package (capstone/evaluation.py),
so the same functions can be called from a notebook.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone.evaluation import cli_evaluate_forecasts

if __name__ == "__main__":
    cli_evaluate_forecasts()
