import unittest
from unittest.mock import Mock
import requests

from external_market_context import (
    refresh_global_market_context,
    format_global_market_context,
)


class GlobalMarketContextTests(unittest.TestCase):
    def test_fetches_both_global_indicators(self):
        session = Mock()
        fear_response = Mock()
        fear_response.json.return_value = {"data": [{"value": "27", "value_classification": "Fear"}]}
        global_response = Mock()
        global_response.json.return_value = {
            "bitcoin_dominance_percentage": 54.32,
            "market_cap_usd": 2000000000000,
            "volume_24h_usd": 80000000000,
        }
        session.get.side_effect = [fear_response, global_response]
        result = refresh_global_market_context(now_ts=100000, session=session, force=True)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["fear_greed"]["value"], 27)
        self.assertEqual(result["global_market"]["bitcoin_dominance_percent"], 54.32)
        self.assertEqual(result["fear_greed"]["fetched_at_utc"], 100000)
        self.assertEqual(session.get.call_count, 2)

    def test_uses_fresh_cache_without_network(self):
        session = Mock()
        previous = {
            "timestamp_utc": 100000,
            "fear_greed": {"value": 50, "classification": "Neutral", "fetched_at_utc": 100000},
            "global_market": {"bitcoin_dominance_percent": 55, "fetched_at_utc": 100000},
        }
        result = refresh_global_market_context(previous, now_ts=100100, session=session)
        self.assertTrue(result["cache_hit"])
        self.assertEqual(session.get.call_count, 0)
        self.assertEqual(result["fear_greed"]["age_seconds"], 100)

    def test_preserves_recent_data_when_provider_fails(self):
        session = Mock()
        session.get.side_effect = requests.Timeout("timeout")
        previous = {
            "timestamp_utc": 90000,
            "fear_greed": {"value": 40, "classification": "Fear"},
            "global_market": {"bitcoin_dominance_percent": 56},
        }
        result = refresh_global_market_context(previous, now_ts=100000, session=session, force=True)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["fear_greed"]["value"], 40)
        self.assertTrue(result["errors"])
        self.assertFalse(result["stale"])

    def test_marks_each_old_provider_stale_independently(self):
        session = Mock()
        fear_response = Mock()
        fear_response.json.return_value = {"data": [{"value": "61", "value_classification": "Greed"}]}
        session.get.side_effect = [fear_response, requests.Timeout("timeout")]
        previous = {
            "timestamp_utc": 70000,
            "fear_greed": {"value": 40, "classification": "Fear", "fetched_at_utc": 70000},
            "global_market": {"bitcoin_dominance_percent": 56, "fetched_at_utc": 70000},
        }
        result = refresh_global_market_context(previous, now_ts=100000, session=session, force=True)
        self.assertFalse(result["fear_greed"]["stale"])
        self.assertTrue(result["global_market"]["stale"])
        self.assertTrue(result["stale"])
        rendered = format_global_market_context(result)
        self.assertIn("دامیننس بیت‌کوین: 56٪ (قدیمی)", rendered)
        self.assertIn("بخشی از داده‌های جهانی دریافت نشد", rendered)

    def test_formats_available_indicators(self):
        text = format_global_market_context({
            "fear_greed": {"value": 72, "classification": "Greed"},
            "global_market": {"bitcoin_dominance_percent": 53.8},
        })
        self.assertIn("72/۱۰۰", text)
        self.assertIn("53.8٪", text)



if __name__ == "__main__":
    unittest.main()
