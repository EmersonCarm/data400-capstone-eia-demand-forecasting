"""Export fixed price baselines, calibration bands, and a forecast-origin audit."""

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

from .files import atomic_write, source_hash
from .forecasting import (PROTOCOL_PATH, available_rows, baseline_predictions, calibration_radii,
                          load_protocol, protocol_hash, runtime_metadata, training_rows)
from . import forecasting as _forecasting_module
from .paths import MONTHLY_DIR


def export_baseline_run(data_path=MONTHLY_DIR / "study_monthly.csv", output_dir=MONTHLY_DIR / "baselines",
                        partitions=("validation", "calibration")):
    """Create the two fixed baselines' forecasts and save them as an immutable, hashed run.

    Returns a dict with the run id, output folder, every forecast made, the calibration
    radii, and the January 2024 origin audit.
    """
    partitions = list(partitions)
    if len(set(partitions)) != len(partitions):
        raise ValueError("Do not repeat partitions.")
    unknown = set(partitions) - {"validation", "calibration", "test"}
    if unknown:
        raise ValueError(f"Unknown partitions: {sorted(unknown)}")
    data_path, output_dir = Path(data_path), Path(output_dir)
    data = pd.read_csv(data_path)
    protocol = load_protocol()
    runtime = runtime_metadata()
    digest = hashlib.sha256(data_path.read_bytes() + PROTOCOL_PATH.read_bytes()
                            + source_hash(__file__, _forecasting_module.__file__).encode()
                            + json.dumps(runtime, sort_keys=True).encode()
                            + ",".join(partitions).encode()).hexdigest()
    run_id = digest[:16]
    run_dir = output_dir / run_id
    all_partitions = sorted(set(partitions) | {"calibration"})
    predictions = baseline_predictions(data, all_partitions, protocol, run_id)
    radii = calibration_radii(predictions, data, protocol, protocol["calibration_available_date"])
    test = predictions.target_month.ge(protocol["partitions"]["test"][0])
    radius = predictions.model_id.map(radii)
    predictions.loc[test, "lower_bound"] = predictions.loc[test, "predicted_price_cents_kwh"] - radius[test]
    predictions.loc[test, "upper_bound"] = predictions.loc[test, "predicted_price_cents_kwh"] + radius[test]
    origin = "2023-12-31"
    audit = dict(origin=origin, target_month="2024-01", protocol_sha256=protocol_hash(protocol),
                 latest_electricity_period=available_rows(data, origin, "electricity", protocol).period.max(),
                 latest_control_period=available_rows(data, origin, "weather", protocol).period.max(),
                 eligible_training_labels=len(training_rows(data, origin, protocol)),
                 initial_validation_training_labels=len(training_rows(data, "2020-12-31", protocol)))
    outputs = {"protocol.json": PROTOCOL_PATH.read_bytes(),
               "calibration_radii.json": (json.dumps(radii, indent=2) + "\n").encode(),
               "january_2024_origin_audit.json": (json.dumps(audit, indent=2) + "\n").encode()}
    for partition in partitions:
        start, end = protocol["partitions"][partition]
        portion = predictions.loc[predictions.target_month.between(start, end)]
        outputs[f"baseline_{partition}.csv"] = portion.to_csv(index=False).encode()
    manifest = dict(run_id=run_id, protocol_sha256=protocol_hash(protocol), runtime=runtime,
                    source_sha256=hashlib.sha256(data_path.read_bytes()).hexdigest(),
                    output_sha256={name: hashlib.sha256(content).hexdigest() for name, content in outputs.items()})
    outputs["run.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
    for name, content in outputs.items():
        path = run_dir / name
        if path.exists() and path.read_bytes() != content:
            raise ValueError(f"Existing run artifact differs: {path}")
    for name, content in outputs.items():
        atomic_write(run_dir / name, content)
    return dict(run_id=run_id, output_dir=run_dir, predictions=predictions, radii=radii, audit=audit,
                files={partition: run_dir / f"baseline_{partition}.csv" for partition in partitions})


def cli_run_baselines():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=MONTHLY_DIR / "study_monthly.csv")
    parser.add_argument("--output-dir", type=Path, default=MONTHLY_DIR / "baselines")
    parser.add_argument("--partitions", nargs="+", choices=("validation", "calibration", "test"),
                        default=["validation", "calibration"])
    args = parser.parse_args()
    if len(set(args.partitions)) != len(args.partitions):
        parser.error("Do not repeat partitions.")
    try:
        result = export_baseline_run(args.data, args.output_dir, args.partitions)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    audit = result["audit"]
    print(f"Saved baseline run {result['run_id']} to {result['output_dir']}")
    print(f"January 2024 electricity cutoff: {audit['latest_electricity_period']}; controls cutoff: {audit['latest_control_period']}")
