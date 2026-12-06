"""Timestamp-safe wildfire holdouts and offline alert replay."""
from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd


def chronological_holdout(data: pd.DataFrame, test_fraction: float = 0.2):
    """Keep every row sharing the cutoff timestamp in the later partition."""
    if not 0 < test_fraction < 1:
        raise ValueError("test_fraction must be strictly between zero and one.")
    if len(data) < 2 or data["datetime"].isna().any():
        raise ValueError("At least two rows with valid timestamps are required.")
    ordered = data.sort_values("datetime", kind="stable")
    split_index = min(len(ordered) - 1, int(len(ordered) * (1 - test_fraction)))
    cutoff = ordered["datetime"].iloc[split_index]
    train = ordered.loc[ordered["datetime"] < cutoff].copy()
    test = ordered.loc[ordered["datetime"] >= cutoff].copy()
    if train.empty or test.empty:
        raise ValueError("Cannot split without cutting a timestamp group; use a longer time range.")
    return train, test


def replay_thresholds(
    times: Iterable,
    labels: Iterable,
    scores: Iterable,
    thresholds: Iterable[float] = (0.25, 0.5, 0.75),
) -> list[dict]:
    """Compare predeclared thresholds; an alert here means one evaluated row."""
    days = pd.DatetimeIndex(pd.to_datetime(list(times))).normalize()
    actual = np.asarray(list(labels))
    probability = np.asarray(list(scores), dtype=float)
    if len(days) == 0 or len(days) != len(actual) or len(actual) != len(probability):
        raise ValueError("Replay needs non-empty, aligned timestamps, labels, and scores.")
    if days.hasnans or not np.isin(actual, (0, 1)).all():
        raise ValueError("Replay needs valid timestamps and binary labels.")
    if not np.isfinite(probability).all() or not ((0 <= probability) & (probability <= 1)).all():
        raise ValueError("Replay scores must be finite probabilities.")
    observed_days = len(days.unique())
    positives = actual == 1
    positive_count = int(positives.sum())
    results = []
    for threshold in thresholds:
        if not np.isfinite(threshold) or not 0 <= threshold <= 1:
            raise ValueError("Thresholds must be finite numbers between zero and one.")
        alerted = probability >= threshold
        true_alerts = int((alerted & positives).sum())
        false_alerts = int((alerted & ~positives).sum())
        total_alerts = true_alerts + false_alerts
        results.append({
            "threshold": float(threshold),
            "true_alert_rows": true_alerts,
            "false_alert_rows": false_alerts,
            "precision": true_alerts / total_alerts if total_alerts else None,
            "recall": true_alerts / positive_count if positive_count else None,
            "observed_days": observed_days,
            "false_alert_rows_per_observed_day": false_alerts / observed_days,
        })
    return results
