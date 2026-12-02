"""Exploratory figures and tables from the development table (2017 to 2021 only).

Command-line wrapper. The code lives in the ``capstone`` package (capstone/explore.py),
so the same functions can be called from a notebook.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone.explore import cli_explore_development

if __name__ == "__main__":
    cli_explore_development()
