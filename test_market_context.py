import unittest
from market_context import summarize_market_breadth


class MarketBreadthTests(unittest.TestCase):
    def test_detects_broad_positive_market(self):
        eligible = [(f"coin{i}-rls", f"COIN{i}IRT", 10000) for i in range(5)]
        stats = {row[0]: {"day_change_percent": value} for row, value in zip(eligible, [1.0, 0.8, 0.5, 0.2, -0.1])}
        result = summarize_market_breadth(eligible, stats, 1800000000)
        self.assertEqual(result["label"], "broad_up")
        self.assertEqual(result["advancing"], 4)
        self.assertEqual(result["declining"], 0)
        self.assertEqual(result["sample_count"], 5)

    def test_detects_broad_negative_market(self):
        eligible = [(f"coin{i}-rls", f"COIN{i}IRT", 10000) for i in range(5)]
        stats = {row[0]: {"day_change_percent": value} for row, value in zip(eligible, [-1.0, -0.8, -0.5, -0.2, 0.1])}
        result = summarize_market_breadth(eligible, stats)
        self.assertEqual(result["label"], "broad_down")
        self.assertEqual(result["declining"], 4)

    def test_ignores_invalid_and_closed_markets(self):
        eligible = [
            ("good-rls", "GOODIRT", 10000),
            ("closed-rls", "CLOSEDIRT", 10000),
            ("bad-rls", "BADIRT", float("nan")),
        ]
        stats = {
            "good-rls": {"day_change_percent": 1.0},
            "closed-rls": {"day_change_percent": 2.0, "is_closed": True},
            "bad-rls": {"day_change_percent": 3.0},
        }
        result = summarize_market_breadth(eligible, stats)
        self.assertEqual(result["sample_count"], 1)
        self.assertEqual(result["advancing"], 1)

    def test_empty_data_is_unknown_not_zero_percent_market(self):
        result = summarize_market_breadth([], {})
        self.assertEqual(result["label"], "unknown")
        self.assertIsNone(result["advance_percent"])


if __name__ == "__main__":
    unittest.main()
