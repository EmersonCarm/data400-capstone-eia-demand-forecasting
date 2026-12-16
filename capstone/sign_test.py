"""Count months where one model beat another and run a two-sided sign test on saved test errors."""

import argparse
import json
from pathlib import Path
from math import comb


def sign_test(errors, model, other):
    a = {r["target_month"]: r["absolute_error_cents_per_kwh"] for r in errors if r["model_id"] == model}
    b = {r["target_month"]: r["absolute_error_cents_per_kwh"] for r in errors if r["model_id"] == other}
    if not a or a.keys() != b.keys():
        raise ValueError(f"{model} and {other} must be scored on the same months")
    wins = sum(a[m] < b[m] for m in a)
    losses = sum(a[m] > b[m] for m in a)
    n = wins + losses  # ties are dropped, as usual for a sign test
    tail = sum(comb(n, k) for k in range(max(wins, losses), n + 1)) / 2**n
    return wins, len(a), min(1.0, 2 * tail)


def cli_sign_test():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", help="evaluation JSON with forecast_errors")
    parser.add_argument("--model", default="ridge")
    parser.add_argument("--against", nargs="+", default=["seasonal_naive", "last_released"])
    args = parser.parse_args()
    errors = json.loads(Path(args.report).read_text(encoding="utf-8"))["forecast_errors"]
    for other in args.against:
        wins, months, p = sign_test(errors, args.model, other)
        print(f"{args.model} beat {other} in {wins} of {months} months, two-sided sign test p = {p:.3f}")

