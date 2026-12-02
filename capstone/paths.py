"""Default folders and files for the capstone, all relative to the repository root."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PROTOCOL_PATH = ROOT / "config" / "monthly_evaluation.json"
PROCEDURE_PATH = ROOT / "config" / "ridge_procedure.json"

RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"
DOCS_DIR = ROOT / "docs"

MONTHLY_SOURCES_DIR = RAW_DIR / "monthly_sources"
ANNUAL_SOURCES_DIR = RAW_DIR / "annual_context"
LEGACY_EIA861M_DIR = RAW_DIR / "eia861m"

MONTHLY_DIR = PROCESSED_DIR / "monthly"
ANNUAL_AUDIT_DIR = PROCESSED_DIR / "annual_audit"
EDA_DIR = MONTHLY_DIR / "exploration"
