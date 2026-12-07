import unittest
from intraday_engine import (
    normalize_ohlcv, aggregate_candles, candles_from_udf,
    calculate_features, evaluate_early_setup, analyze_price_wave,
)


def make_candles(count=120, trend=0.003):
    rows = []
    price = 100.0
    for i in range(count):
        nxt = price * (1 + trend)
        rows.append({
            "time": 1_800_000_000 + i * 300,
            "open": price, "high": nxt * 1.002,
            "low": price * 0.998, "close": nxt,
            "volume": 100 + (20 if i == count - 1 else 0),
        })
        price = nxt
    return rows


def make_wave_candles(hourly_returns):
    prices = [100.0]
    for hourly_return in hourly_returns:
        factor = (1 + hourly_return / 100) ** (1 / 12)
        for _ in range(12):
            prices.append(prices[-1] * factor)
    rows = []
    for index, price in enumerate(prices):
        rows.append({
            "time": 1_800_000_000 + index * 300,
            "open": price, "high": price * 1.001,
            "low": price * 0.999, "close": price,
            "volume": 100.0,
        })
    return rows


class IntradayEngineTests(unittest.TestCase):
    def test_normalize_removes_invalid_and_deduplicates(self):
        rows = make_candles(4)
        rows.append(dict(rows[-1]))
        rows.append({"time": 2, "open": -1, "high": 1, "low": 1, "close": 1, "volume": 1})
        result = normalize_ohlcv(rows)
        self.assertEqual(len(result), 4)

    def test_aggregate_requires_three_complete_five_minute_bars(self):
        rows = make_candles(6)
        grouped = aggregate_candles(rows)
        self.assertEqual(len(grouped), 2)
        self.assertAlmostEqual(grouped[0]["open"], rows[0]["open"])
        self.assertAlmostEqual(grouped[0]["close"], rows[2]["close"])
        self.assertAlmostEqual(grouped[0]["volume"], sum(x["volume"] for x in rows[:3]))

    def test_aggregate_rejects_bucket_with_missing_five_minute_slot(self):
        rows = make_candles(6)
        del rows[1]
        grouped = aggregate_candles(rows)
        self.assertEqual(len(grouped), 1)
        self.assertEqual(grouped[0]["time"], rows[2]["time"])

    def test_aggregate_rejects_misaligned_five_minute_timestamps(self):
        rows = make_candles(6)
        for row in rows:
            row["time"] += 60
        self.assertEqual(aggregate_candles(rows), [])

    def test_udf_conversion_excludes_unclosed_candle(self):
        rows = make_candles(3)
        payload = {
            "t": [x["time"] for x in rows],
            "o": [x["open"] for x in rows],
            "h": [x["high"] for x in rows],
            "l": [x["low"] for x in rows],
            "c": [x["close"] for x in rows],
            "v": [x["volume"] for x in rows],
        }
        result = candles_from_udf(payload, rows[-1]["time"] + 299, 300)
        self.assertEqual(len(result), 2)

    def test_normalized_market_data_payload_is_accepted(self):
        rows = make_candles(70)
        payload = {
            "time": [x["time"] for x in rows],
            "open": [x["open"] for x in rows],
            "high": [x["high"] for x in rows],
            "low": [x["low"] for x in rows],
            "close": [x["close"] for x in rows],
            "volume": [x["volume"] for x in rows],
        }
        result = candles_from_udf(payload, rows[-1]["time"] + 300, 300)
        self.assertEqual(len(result), 70)
        self.assertEqual(result[-1]["close"], rows[-1]["close"])

    def test_features_calculate_indicators_and_structure(self):
        features = calculate_features(make_candles(), expected_interval_seconds=300)
        self.assertEqual(features["status"], "ok")
        self.assertIsNotNone(features["ema20"])
        self.assertIsNotNone(features["ema50"])
        self.assertIsNotNone(features["rsi14"])
        self.assertIsNotNone(features["macd_hist"])
        self.assertEqual(features["market_structure"]["status"], "uptrend")
        self.assertEqual(len(features["recent_candles"]), 20)

    def test_features_use_only_contiguous_suffix_after_a_candle_gap(self):
        rows = make_candles(70)
        del rows[65]
        features = calculate_features(rows, expected_interval_seconds=300)
        self.assertEqual(features["status"], "insufficient_data")
        self.assertEqual(features["candles"], 4)

    def test_short_data_never_becomes_setup(self):
        short = calculate_features(make_candles(30))
        result = evaluate_early_setup(short, short)
        self.assertEqual(result["stage"], "unknown")

    def test_early_setup_is_watch_without_higher_timeframe_confirmation(self):
        base = {
            "status": "ok",
            "market_structure": {"status": "uptrend"},
            "ema20": 105.0, "ema50": 103.0,
            "macd_hist": 0.5, "rsi14": 61.0,
            "rvol20": 1.3, "atr14": 2.0, "close": 106.0,
        }
        result = evaluate_early_setup(base, base)
        self.assertEqual(result["stage"], "forming")
        self.assertIn("تأیید تایم‌فریم‌های ۱ و ۴ ساعت دریافت نشده", result["reasons"])

    def test_buy_confirmation_requires_both_one_hour_and_four_hour_uptrends(self):
        base = {
            "status": "ok",
            "market_structure": {"status": "uptrend"},
            "ema20": 105.0, "ema50": 103.0,
            "macd_hist": 0.5, "rsi14": 61.0,
            "rvol20": 1.3, "atr14": 2.0, "close": 106.0,
        }
        hourly = {"status": "ok", "market_structure": {"status": "uptrend"}}
        four_hour = {"status": "ok", "market_structure": {"status": "uptrend"}}
        result = evaluate_early_setup(base, base, hourly, four_hour)
        self.assertEqual(result["stage"], "buy_confirmed")

        four_hour["market_structure"] = {"status": "range"}
        result = evaluate_early_setup(base, base, hourly, four_hour)
        self.assertEqual(result["stage"], "forming")


    def test_wave_detects_early_recovery_after_impulse_and_controlled_pullback(self):
        wave = analyze_price_wave(make_wave_candles([3.0, -2.0, 0.5, 0.4]))
        self.assertTrue(wave["correction_recovery"])
        self.assertTrue(any("رشد ساعتی، اصلاح کنترل‌شده و شروع بازگشت" in item for item in wave["triggers"]))

    def test_wave_does_not_flag_when_recovery_has_not_started(self):
        wave = analyze_price_wave(make_wave_candles([3.0, -2.0, -0.1, -0.1]))
        self.assertFalse(wave["correction_recovery"])
    
    # Regression: second pass with hourly candles must promote WATCH to alert.\n    def test_strong_rising_wave_can_alert_before_four_hour_buy_confirmation(self):
        base = {
            "status": "ok",
            "market_structure": {"status": "uptrend"},
            "ema20": 105.0, "ema50": 103.0,
            "macd_hist": 0.5, "rsi14": 64.0,
            "rvol20": 1.05, "atr14": 2.0, "close": 106.0,
        }
        hourly = {"status": "ok", "market_structure": {"status": "uptrend"}, "close": 105.5}
        four_hour = {"status": "ok", "market_structure": {"status": "range"}, "close": 104.0}
        wave = {"triggers": ["3h +5.60%"], "correction_recovery": False}
        result = evaluate_early_setup(
            base, base, hourly, four_hour, live_price=106.0, price_wave=wave
        )
        self.assertEqual(result["stage"], "momentum_alert")
        self.assertIn("3h +5.60%", result["reasons"])


    def test_wave_pattern_adds_internal_watch_before_all_indicators_confirm(self):
        base = {
            "status": "ok",
            "market_structure": {"status": "mixed"},
            "ema20": 104.0, "ema50": 105.0,
            "macd_hist": -0.1, "rsi14": 45.0,
            "rvol20": 1.0, "atr14": 2.0, "close": 104.5,
        }
        wave = {"correction_recovery": True}
        result = evaluate_early_setup(base, base, price_wave=wave)
        self.assertEqual(result["stage"], "forming")
        self.assertEqual(result["wave_pattern"], "correction_recovery")

    def test_wave_watch_never_bypasses_range_or_buy_confirmation(self):
        base = {
            "status": "ok",
            "market_structure": {"status": "range"},
            "ema20": 104.0, "ema50": 105.0,
            "macd_hist": -0.1, "rsi14": 45.0,
            "rvol20": 1.0, "atr14": 2.0, "close": 104.5,
        }
        wave = {"correction_recovery": True}
        result = evaluate_early_setup(base, base, price_wave=wave)
        self.assertEqual(result["stage"], "not_ready")

        base["market_structure"] = {"status": "mixed"}
        hourly = {"status": "ok", "market_structure": {"status": "uptrend"}}
        four_hour = {"status": "ok", "market_structure": {"status": "uptrend"}}
        result = evaluate_early_setup(
            base, base, hourly, four_hour, price_wave=wave
        )
        self.assertEqual(result["stage"], "forming")


if __name__ == "__main__":
    unittest.main()
