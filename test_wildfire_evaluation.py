"""Tests for grouped wildfire evaluation (no model training required)."""
import unittest

import pandas as pd

from wildfire_evaluation import chronological_holdout, replay_thresholds


class WildfireEvaluationTests(unittest.TestCase):
    def test_shared_boundary_moves_the_entire_group_to_test(self):
        frame = pd.DataFrame({
            "datetime": pd.to_datetime(["2024-02-02", "2024-02-01", "2024-02-03",
                                        "2024-02-02", "2024-02-02"]),
        })
        train, test = chronological_holdout(frame, test_fraction=0.4)
        self.assertEqual((len(train), len(test)), (1, 4))
        self.assertLess(train["datetime"].max(), test["datetime"].min())

    def test_impossible_split_is_rejected(self):
        frame = pd.DataFrame({"datetime": pd.to_datetime(["2024-02-01", "2024-02-01"])})
        with self.assertRaisesRegex(ValueError, "timestamp group"):
            chronological_holdout(frame)

    def test_replay_counts_false_alert_rows_on_observed_days(self):
        results = replay_thresholds(
            ["2024-02-01", "2024-02-01", "2024-02-03"],
            [0, 1, 0], [0.8, 0.5, 0.2], [0.5, 1.0],
        )
        self.assertEqual(results[0]["true_alert_rows"], 1)
        self.assertEqual(results[0]["false_alert_rows_per_observed_day"], 0.5)
        self.assertEqual(results[0]["precision"], 0.5)
        self.assertIsNone(results[1]["precision"])
