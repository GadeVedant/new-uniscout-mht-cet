"""
Standalone training script for the B/D Pharmacy cutoff prediction model.

Usage:
    python train_pharmacy.py
    python train_pharmacy.py --dry-run
    python train_pharmacy.py --data-dir /path/to/pharmacy/csvs --model-dir ./models/pharmacy

The script reads pharmacy CSVs from the backend-mhtcet data directory by default.
It trains the same LightGBM + Ridge pipeline as the engineering model but on
pharmacy-specific data, and saves artifacts to models/pharmacy/.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys

from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Train the B/D Pharmacy cutoff prediction model"
    )
    parser.add_argument("--dry-run", action="store_true", help="Run pipeline without saving artifacts")
    parser.add_argument(
        "--data-dir",
        default=os.getenv("PHARMACY_DATA_DIR", "../backend-mhtcet/data"),
        help="Directory containing pharmacy CAP CSVs",
    )
    parser.add_argument(
        "--model-dir",
        default=os.getenv("PHARMACY_MODEL_DIR", "./models/pharmacy"),
        help="Directory to write pharmacy model artifacts",
    )
    args = parser.parse_args()

    logger.info("Data dir : %s", args.data_dir)
    logger.info("Model dir: %s", args.model_dir)
    logger.info("Dry run  : %s", args.dry_run)

    from app.pharmacy_data_loader import PharmacyDataLoader
    from app.feature_engineer import FeatureEngineer
    from app.trainer import Trainer
    from app.cold_start_handler import ColdStartHandler

    logger.info("Loading pharmacy data...")
    loader = PharmacyDataLoader()
    df = loader.load(args.data_dir)
    if df.empty:
        logger.error("No pharmacy data found in %s — aborting.", args.data_dir)
        sys.exit(1)
    logger.info("Loaded %d rows", len(df))

    logger.info("Engineering features...")
    fe = FeatureEngineer(scaler_path=f"{args.model_dir}/feature_scaler.pkl")
    df_feat = fe.fit_transform(df)
    logger.info("Feature matrix shape: %s", df_feat.shape)

    logger.info("Training pharmacy model...")
    trainer = Trainer()
    result = trainer.train(df_feat, args.model_dir, dry_run=args.dry_run)

    logger.info("=" * 50)
    logger.info("Training complete")
    mae     = result.get("validation_mae")
    within1 = result.get("validation_within_1_accuracy")
    dir_acc = result.get("validation_directional_accuracy")
    calib   = result.get("calibration_coverage")
    val_yr  = result.get("validation_year", "N/A")

    print(f"\n=== Pharmacy model — primary validation (year={val_yr}) ===")
    print(f"  MAE              : {mae:.4f}"     if mae     is not None else "  MAE: N/A")
    print(f"  Within-±1 acc    : {within1:.4f}" if within1 is not None else "  Within-±1 acc: N/A")
    within3 = result.get("validation_within_3_accuracy")
    print(f"  Within-±3 acc    : {within3:.4f}" if within3 is not None else "  Within-±3 acc: N/A")
    print(f"  Directional acc  : {dir_acc:.4f}" if dir_acc is not None else "  Directional acc: N/A")
    print(f"  Calibration cov  : {calib:.4f}"   if calib   is not None else "  Calibration cov: N/A")

    if result.get("metrics_by_category"):
        print("\nMetrics by category:")
        for cat, m in result["metrics_by_category"].items():
            print(f"  {cat}: MAE={m['mae']:.4f}  Within±1={m['within_1_accuracy']:.4f}  n={m['n']}")


if __name__ == "__main__":
    main()
