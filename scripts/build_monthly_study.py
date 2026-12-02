"""Normalize cached study sources, retaining weather coverage and source provenance.

Command-line wrapper. The code lives in the ``capstone`` package (capstone/study.py),
so the same functions can be called from a notebook.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone.study import cli_build_monthly_study

if __name__ == "__main__":
    cli_build_monthly_study()
