"""Build the historical case study and household scenarios using capstone.history."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone.history import cli_build_historical_case_study

if __name__ == "__main__":
    cli_build_historical_case_study()
