"""Count months where one model beat another and run a two-sided sign test.

Command-line wrapper. The code lives in the ``capstone`` package (capstone/sign_test.py).
Example: python scripts/paired_sign_test.py data/processed/monthly/historical/runs/RUN/test_comparison.json
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capstone.sign_test import cli_sign_test

if __name__ == "__main__":
    cli_sign_test()
