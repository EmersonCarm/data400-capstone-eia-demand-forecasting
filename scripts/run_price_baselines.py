"""Export fixed price baselines, calibration bands, and a forecast-origin audit.

Command-line wrapper. The code lives in the ``capstone`` package (capstone/baselines.py),
so the same functions can be called from a notebook.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone.baselines import cli_run_baselines

if __name__ == "__main__":
    cli_run_baselines()
