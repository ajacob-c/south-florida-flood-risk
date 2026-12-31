"""Scaling and risk-index functions (pure pandas, no GIS dependencies)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def minmax(s: pd.Series, clip_pct: float = 0.99) -> pd.Series:
    """Scale to 0-1. Values above the `clip_pct` quantile are capped first so a few
    extreme tracts don't squash everyone else toward zero."""
    # coerce causes non-numeric entries become NaN
    s = pd.to_numeric(s, errors="coerce")
    if s.notna().sum() == 0:
        return s
    hi = s.quantile(clip_pct)
    lo = s.min()
    s = s.clip(upper=hi)
    if hi == lo:
        return pd.Series(0.0, index=s.index).where(s.notna())
    return (s - lo) / (hi - lo)


def weighted_mean(df: pd.DataFrame, weights: dict[str, float]) -> pd.Series:
    """Weighted mean across columns, renormalizing weights over non-missing values."""
    column_names = list(weights)
    w = pd.Series(weights, dtype=float)
    #get a dataframe with just these columns
    vals = df[column_names]
    #mask is a the dataframe with just bool values true if number or false if NaN
    mask = vals.notna()
    # multiplies each value with it's weight, then adds accross column
    numerator = (vals.fillna(0) * w).sum(axis=1)
    # sum up all weight columns per record. multiply by mask so that no data won't drag down the score
    denominator = (mask * w).sum(axis=1)
    return (numerator / denominator).where(denominator > 0)


def compute_risk_index(
    df: pd.DataFrame,
    exposure_weights: dict[str, float],
    risk_weights: dict[str, float],
    history_weights: dict[str, float],
    vulnerability_col: str = "svi",
) -> pd.DataFrame:
    """Add scaled components, `exposure`, `vulnerability`, and `risk` columns (0-1)."""
    out = df.copy()
    for col in exposure_weights:
        out[f"{col}_scaled"] = minmax(out[col])
    scaled = {f"{c}_scaled": w for c, w in exposure_weights.items()}
    for col in history_weights:
        out[f"{col}_scaled"] = minmax(out[col])
    history_scaled = {f"{c}_scaled": w for c, w in history_weights.items()}
    out["exposure"] = weighted_mean(out, scaled)
    out["history"] = weighted_mean(out, history_scaled)
    out["vulnerability"] = pd.to_numeric(out[vulnerability_col], errors="coerce").clip(0, 1)
    out["risk"] = (
        risk_weights["exposure"] * out["exposure"] +
        risk_weights["history"] * out["history"] +
        risk_weights["vulnerability"] * out["vulnerability"]
    )
    return out


def label_quadrant(df: pd.DataFrame, threshold: float = 0.5) -> pd.Series:
    """Label tracts by exposure x vulnerability.

    Deliberately 2D: `history` feeds into the scalar `risk` score (see
    `compute_risk_index`) but is not an axis here. This keeps the quadrant
    answering "physical exposure vs. ability to recover" rather than overall
    risk, so a tract can rank high on `risk` from claims history alone while
    still landing in a lower-exposure or lower-vulnerability quadrant. That
    mismatch is expected, not a bug.
    """
    hi_e = df["exposure"] >= threshold
    hi_v = df["vulnerability"] >= threshold
    labels = np.select(
        [hi_e & hi_v, hi_e & ~hi_v, ~hi_e & hi_v],
        ["High exposure / High vulnerability", "High exposure / Lower vulnerability",
         "Lower exposure / High vulnerability"],
        default="Lower exposure / Lower vulnerability",
    )
    return pd.Series(labels, index=df.index).where(df["exposure"].notna() & df["vulnerability"].notna())
