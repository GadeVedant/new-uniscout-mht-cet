"""
PharmacyDataLoader: reads B Pharmacy and D Pharmacy CAP cutoff CSVs
from the backend-mhtcet data directory and returns a normalised DataFrame
in the same schema as DataLoader (engineering), so the same FeatureEngineer
and Trainer pipeline can train a pharmacy-specific model.

File naming convention (input):
    <YEAR>BPHARMA_CAP<R>_CutOff.csv   e.g. 2025BPHARMA_CAP1_CutOff.csv
    <YEAR>DPHARMACY_CAP<R>.csv         e.g. 2025DPHARMACY_CAP1.csv
    <YEAR>SeatMatrix bpharmacy.csv     e.g. 2025SeatMatrix bpharmacy.csv

Output columns (matches engineering DataLoader schema):
    college_code, branch_name, branch_name_norm, branch_code,
    category, location, district, college_type, college_name,
    cutoff_percentile, round, year, total_seats,
    gender, reservation_category, university_scope, special_quota
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

import numpy as np
import pandas as pd

from app.data_loader import (
    decompose_categories,
    normalise_college_code,
    resolve_district,
)

logger = logging.getLogger(__name__)

# CAP round label → numeric
_ROUND_MAP = {
    "CAP Round I":   1,
    "CAP Round II":  2,
    "CAP Round III": 3,
    "CAP Round IV":  4,
    "I": 1, "II": 2, "III": 3, "IV": 4,
    "1": 1, "2": 2,  "3": 3,   "4": 4,
}


def _cap_round_int(raw: str) -> int | None:
    return _ROUND_MAP.get(str(raw).strip(), None)


class PharmacyDataLoader:
    """Loads B/D Pharmacy CAP cutoff CSVs and seat matrix into a training DataFrame."""

    def load(self, data_dir: str) -> pd.DataFrame:
        """Load all pharmacy CSVs from *data_dir* and return a clean DataFrame."""
        data_path = Path(data_dir)

        cutoff_files = self._find_cutoff_files(data_path)
        if not cutoff_files:
            logger.warning("PharmacyDataLoader: no cutoff files found in %s", data_dir)
            return pd.DataFrame()

        frames = []
        for f in cutoff_files:
            meta = self._parse_filename(f.name)
            if meta is None:
                logger.warning("PharmacyDataLoader: skipping unrecognised filename %s", f.name)
                continue
            round_num, year = meta
            try:
                df = pd.read_csv(f)
            except Exception as exc:
                logger.warning("PharmacyDataLoader: failed to read %s: %s", f.name, exc)
                continue
            df = self._normalise(df, round_num, year)
            frames.append(df)
            logger.info(
                "PharmacyDataLoader: loaded %s — %d rows (round=%d, year=%d)",
                f.name, len(df), round_num, year,
            )

        if not frames:
            return pd.DataFrame()

        df = pd.concat(frames, ignore_index=True)
        logger.info("PharmacyDataLoader: total rows after concat = %d", len(df))

        # Decompose category codes into sub-fields
        df = decompose_categories(df)

        # Join seat matrix
        seat_df = self._load_seat_matrix(data_path)
        if not seat_df.empty:
            df = self._join_seat_matrix(df, seat_df)
        else:
            df["total_seats"] = np.nan

        # Add exam_type marker so FeatureEngineer can track it
        df["exam_type"] = "pharma"

        logger.info(
            "PharmacyDataLoader: final dataset — %d rows, %d columns",
            len(df), len(df.columns),
        )
        return df.reset_index(drop=True)

    # ------------------------------------------------------------------
    # File discovery
    # ------------------------------------------------------------------

    def _find_cutoff_files(self, data_path: Path) -> list[Path]:
        """Find all B/D Pharmacy cutoff CSVs, sorted by year then round."""
        pattern = re.compile(
            r"(\d{4})(BPHARMA|DPHARMACY)_CAP(\d).*\.csv$", re.IGNORECASE
        )
        matches = []
        for f in data_path.glob("*.csv"):
            m = pattern.match(f.name)
            if m:
                year  = int(m.group(1))
                round_num = int(m.group(3))
                matches.append((year, round_num, f))
        matches.sort(key=lambda x: (x[0], x[1]))
        return [f for _, _, f in matches]

    def _parse_filename(self, name: str) -> tuple[int, int] | None:
        """Extract (round, year) from pharmacy filename."""
        m = re.match(
            r"(\d{4})(BPHARMA|DPHARMACY)_CAP(\d).*\.csv$", name, re.IGNORECASE
        )
        if not m:
            return None
        year      = int(m.group(1))
        round_num = int(m.group(3))
        return round_num, year

    # ------------------------------------------------------------------
    # Normalisation
    # ------------------------------------------------------------------

    def _normalise(self, df: pd.DataFrame, round_num: int, year: int) -> pd.DataFrame:
        """Standardise column names and types; add round/year from filename."""
        col_map = {
            "Year":         "raw_year",
            "Branch_Name":  "branch_name",
            "CAP_Round":    "raw_cap_round",
            "College_Code": "college_code",
            "College_Name": "college_name",
            "Location":     "location",
            "College_Type": "college_type",
            "Category":     "category",
            "Seat_Type":    "seat_type",
            "Gender":       "gender_raw",
            "Rank":         "rank",
            "Percentile":   "cutoff_percentile",
        }
        df = df.rename(columns={k: v for k, v in col_map.items() if k in df.columns})

        # Authoritative round / year from filename
        df["round"] = round_num
        df["year"]  = year

        # College code — zero-padded 5-digit
        if "college_code" in df.columns:
            df["college_code"] = df["college_code"].apply(normalise_college_code)

        # Branch normalisation
        if "branch_name" in df.columns:
            df["branch_name"]      = df["branch_name"].str.strip()
            df["branch_name_norm"] = (
                df["branch_name"]
                .str.strip()
                .str.lower()
                .str.replace(r"\s+", " ", regex=True)
            )
            df["branch_code"] = df["branch_name_norm"]   # use name as branch_code proxy
            df["branch_name_prefix"] = df["branch_name_norm"].str[:40]

        # District from location
        if "location" in df.columns:
            df["district"] = df["location"].fillna("").apply(resolve_district)

        # Cutoff to numeric. For rows where Percentile is blank but Rank exists,
        # mark them with a flag but do NOT fabricate a percentile — rank-to-percentile
        # conversion is exam-specific and unreliable for pharmacy.
        # We keep actual percentile rows only; rank-only rows are dropped.
        if "cutoff_percentile" in df.columns:
            df["cutoff_percentile"] = pd.to_numeric(df["cutoff_percentile"], errors="coerce")

        if "rank" in df.columns:
            rank_only = df["cutoff_percentile"].isna() if "cutoff_percentile" in df.columns else pd.Series([True] * len(df))
            if rank_only.any():
                logger.info(
                    "PharmacyDataLoader: dropping %d rank-only rows (no percentile available)",
                    rank_only.sum(),
                )
                df = df[~rank_only] if "cutoff_percentile" in df.columns else pd.DataFrame(columns=df.columns)

        if "cutoff_percentile" in df.columns:
            bad = (
                df["cutoff_percentile"].isna() |
                (df["cutoff_percentile"] < 0)  |
                (df["cutoff_percentile"] > 100)
            )
            if bad.any():
                logger.warning(
                    "PharmacyDataLoader: dropping %d rows with invalid cutoff", bad.sum()
                )
                df = df[~bad]

        # Drop columns not needed downstream
        drop = ["raw_year", "raw_cap_round", "seat_type", "gender_raw", "rank"]
        df = df.drop(columns=[c for c in drop if c in df.columns])

        return df

    # ------------------------------------------------------------------
    # Seat matrix
    # ------------------------------------------------------------------

    def _load_seat_matrix(self, data_path: Path) -> pd.DataFrame:
        """Load all pharmacy seat matrix CSVs."""
        pattern = re.compile(r"(\d{4})SeatMatrix bpharmacy\.csv$", re.IGNORECASE)
        frames = []
        for f in sorted(data_path.glob("*SeatMatrix bpharmacy*.csv")):
            m = pattern.match(f.name)
            if not m:
                continue
            year = int(m.group(1))
            try:
                sm = pd.read_csv(f)
            except Exception as exc:
                logger.warning("PharmacyDataLoader: failed to read seat matrix %s: %s", f.name, exc)
                continue

            # Normalise columns — these files may have varied headers
            sm.columns = [c.strip() for c in sm.columns]
            # Try common aliases
            rename = {}
            for col in sm.columns:
                cl = col.lower().strip()
                if cl in ("college code", "college_code"):
                    rename[col] = "college_code"
                elif cl in ("branch name", "branch_name"):
                    rename[col] = "branch_name"
                elif cl in ("intake", "sanctioned intake", "approved intake"):
                    rename[col] = "intake"
            sm = sm.rename(columns=rename)

            if "college_code" in sm.columns:
                sm["college_code"] = sm["college_code"].apply(normalise_college_code)
            if "branch_name" in sm.columns:
                sm["branch_name_prefix"] = (
                    sm["branch_name"].fillna("").astype(str)
                    .str.strip().str.lower()
                    .str.replace(r"\s+", " ", regex=True)
                    .str[:40]
                )
            sm["year"] = year  # integer year from filename (e.g. 2025)
            # Seat matrix 'year' column may be "2025-26" — normalise to int
            if "year" in sm.columns and sm["year"].dtype == object:
                sm["year"] = sm["year"].str[:4].astype(int, errors="ignore")
            if "intake" in sm.columns:
                sm["intake"] = pd.to_numeric(sm["intake"], errors="coerce")

            frames.append(sm)
            logger.info("PharmacyDataLoader: loaded seat matrix %s", f.name)

        if not frames:
            return pd.DataFrame()
        return pd.concat(frames, ignore_index=True)

    def _join_seat_matrix(self, df: pd.DataFrame, seat_df: pd.DataFrame) -> pd.DataFrame:
        """Join seat matrix on (college_code, branch_name_prefix, year).

        The seat matrix uses generic 'Pharmacy' as branch_name while cutoff
        files use 'B Pharmacy' / 'D Pharmacy'. We normalise both sides to
        strip the leading 'b ' / 'd ' so 'b pharmacy' → 'pharmacy' and the
        join key matches.
        """
        if "intake" not in seat_df.columns:
            df["total_seats"] = np.nan
            return df

        def _pharmacy_key(s: str) -> str:
            """Strip leading 'b ' / 'd ' so both sides resolve to 'pharmacy'."""
            s = s.strip().lower()
            if s.startswith(("b ", "d ")):
                s = s[2:].strip()
            return s[:40]

        # Normalise both sides
        df["_seat_key"]      = df["branch_name_norm"].apply(_pharmacy_key)
        seat_df["_seat_key"] = (
            seat_df["branch_name_prefix"].fillna("").apply(_pharmacy_key)
            if "branch_name_prefix" in seat_df.columns
            else seat_df["branch_name"].fillna("").astype(str).str.strip().str.lower().str[:40].apply(_pharmacy_key)
        )

        key = ["college_code", "_seat_key", "year"]

        # Aggregate intake per key
        agg = (
            seat_df.dropna(subset=["intake"])
            .groupby(key, as_index=False)["intake"]
            .sum()
            .rename(columns={"intake": "total_seats"})
        )

        df = df.merge(agg, on=key, how="left")
        df = df.drop(columns=["_seat_key"])

        matched = df["total_seats"].notna().sum()
        logger.info(
            "PharmacyDataLoader: seat matrix join — %d / %d rows matched",
            matched, len(df),
        )
        return df
