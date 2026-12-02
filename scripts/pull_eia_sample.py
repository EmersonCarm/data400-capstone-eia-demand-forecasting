"""Download hourly demand and forecasts for one balancing authority from EIA-930.

Command-line wrapper. The code lives in the ``capstone`` package (capstone/hourly.py),
so the same functions can be called from a notebook.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone.hourly import cli_pull_hourly_demand

if __name__ == "__main__":
    cli_pull_hourly_demand()
