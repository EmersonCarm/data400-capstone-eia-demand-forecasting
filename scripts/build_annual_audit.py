"""Reconcile the monthly study with annual EIA records and export verified data-center context.

Command-line wrapper. The code lives in the ``capstone`` package (capstone/audit.py),
so the same functions can be called from a notebook.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone.audit import cli_build_annual_audit

if __name__ == "__main__":
    cli_build_annual_audit()
