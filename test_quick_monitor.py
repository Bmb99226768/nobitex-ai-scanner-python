import unittest
from unittest.mock import patch

import quick_monitor


class QuickMonitorTests(unittest.TestCase):
    def test_market_filter_enforces_toman_price_bounds_and_quote(self):
        markets = {
            "btc-rls": {"last_price_toman": 120000},
            "cheap-rls": {"last_price_toman": 1000},
            "expensive-rls": {"last_price_toman": 500000},
            "usd-usdt": {"last_price_toman": 50000},
            "closed-rls": {"last_price_toman": 50000, "is_closed": True},
        }
        selected = quick_monitor._eligible_markets(markets)
        self.assertEqual([row[0] for row in selected], ["btc-rls"])
        self.assertEqual(selected[0][1], "BTCIRT")

    @patch("quick_monitor.time.sleep")
    @patch("quick_monitor.save_state")
    @patch("quick_monitor.load_state")
    @patch("quick_monitor.get_market_candles", return_value=None)
    @patch("quick_monitor.get_toman_market_stats")
    @patch("quick_monitor.now_record", return_value={"timestamp_utc": 1800000000})
    def test_failed_candle_fetch_is_counted_and_never_sends_alert(
        self, _now, market_stats, get_candles, load_state, save_state, _sleep
    ):
        market_stats.return_value = {
            "btc-rls": {"last_price_toman": 120000},
            "below-rls": {"last_price_toman": 900},
        }
        load_state.return_value = {
            "features": {}, "feature_history": {}, "pending_notifications": [],
            "market_snapshots": {
                "btc-rls": [{
                    "timestamp_utc": 1799999100,
                    "price_toman": 118000,
                    "day_change_percent": 0.0,
                }]
            },
        }

        result = quick_monitor.run_quick_monitor()

        self.assertEqual(result, 1)
        get_candles.assert_called_once_with(
            symbol="BTCIRT", timeframe="5", count=190
        )
        saved = save_state.call_args.args[1]
        self.assertEqual(saved["scan_metrics"]["eligible_markets"], 1)
        self.assertEqual(saved["scan_metrics"]["failed_requests_or_processing"], 1)
        self.assertEqual(saved["scan_metrics"]["request_status_counts"]["no_data"], 1)
        self.assertEqual(saved["pending_notifications"], [])


    def test_snapshot_selector_monitors_all_prices_but_only_selects_movers(self):
        state = {"market_snapshots": {
            "btc-rls": [{"timestamp_utc": 1800000000 - 900, "price_toman": 10000, "day_change_percent": 0.0}],
            "eth-rls": [{"timestamp_utc": 1800000000 - 900, "price_toman": 20000, "day_change_percent": 0.0}],
        }}
        eligible = [
            ("btc-rls", "BTCIRT", 10080),
            ("eth-rls", "ETHIRT", 20020),
        ]
        selected = quick_monitor._select_candle_candidates(eligible, state, 1800000000)
        self.assertEqual([item[0] for item in selected], ["btc-rls"])
        self.assertEqual(state["market_snapshots"]["eth-rls"][-1]["price_toman"], 20020)

    def test_one_hour_gradual_move_is_detected_with_retained_snapshots(self):
        now = 1800000000
        state = {"market_snapshots": {
            "btc-rls": [
                {
                    "timestamp_utc": now - 3600 + i * 300,
                    "price_toman": 10000 + i * 9,
                    "day_change_percent": 0.0,
                }
                for i in range(12)
            ]
        }}
        selected = quick_monitor._select_candle_candidates(
            [("btc-rls", "BTCIRT", 10110)], state, now
        )
        self.assertEqual([item[0] for item in selected], ["btc-rls"])
        self.assertEqual(len(state["market_snapshots"]["btc-rls"]), 13)

    def test_first_snapshot_only_establishes_baseline_unless_daily_move_is_large(self):
        state = {"market_snapshots": {}}
        eligible = [
            ("btc-rls", "BTCIRT", 10000),
            ("move-rls", "MOVEIRT", 1500),
        ]
        state["_current_market_stats"] = {
            "btc-rls": {"day_change_percent": 0.2},
            "move-rls": {"day_change_percent": 2.0},
        }
        selected = quick_monitor._select_candle_candidates(eligible, state, 1800000000)
        self.assertEqual([item[0] for item in selected], ["move-rls"])
        self.assertNotIn("_current_market_stats", state)  # caller owns cleanup

    @patch("quick_monitor.send_bale_message", return_value={"sent": True})
    def test_setup_alert_sends_once_and_persists_cooldown(self, send_message):
        state = {}
        setup = {"stage": "buy_confirmed", "reasons": ["تأیید روند چندتایم‌فریمی"]}
        first = quick_monitor._send_setup_alert(state, "btc-rls", 120000, setup, 1800000000)
        second = quick_monitor._send_setup_alert(state, "btc-rls", 120000, setup, 1800000100)
        self.assertEqual(first, "sent")
        self.assertEqual(second, "cooldown")
        self.assertEqual(send_message.call_count, 1)
        self.assertEqual(state["sent_alerts"]["btc-rls:buy_confirmed"], 1800000000)

    @patch("quick_monitor.send_bale_message", return_value={"sent": False, "reason": "missing config"})
    def test_failed_setup_alert_is_not_marked_as_sent(self, send_message):
        state = {}
        setup = {"stage": "buy_confirmed", "reasons": ["تأیید روند"]}
        result = quick_monitor._send_setup_alert(state, "btc-rls", 120000, setup, 1800000000)
        self.assertEqual(result, "failed")
        self.assertNotIn("btc-rls:buy_confirmed", state.get("sent_alerts", {}))



    @patch.dict("os.environ", {"QUICK_MONITOR_DISABLE_NOTIFICATIONS": "1"})
    @patch("quick_monitor.send_bale_message")
    def test_smoke_test_mode_suppresses_confirmed_entry_alert(self, send_message):
        result = quick_monitor._send_setup_alert(
            {}, "btc-rls", 120000,
            {"stage": "buy_confirmed", "reasons": ["تأیید"]},
            1800000000,
        )
        self.assertEqual(result, "disabled")
        send_message.assert_not_called()

    @patch("quick_monitor.send_bale_message")
    def test_forming_wave_never_sends_notification(self, send_message):
        result = quick_monitor._send_setup_alert(
            {}, "btc-rls", 120000,
            {"stage": "forming", "reasons": ["موج در حال شکل‌گیری"]},
            1800000000,
        )
        self.assertEqual(result, "not_alertable")
        send_message.assert_not_called()

    @patch("quick_monitor.send_bale_message", return_value={"sent": True})
    def test_strong_momentum_alert_sends_and_applies_per_symbol_cooldown(self, send_message):
        state = {}
        setup = {
            "stage": "momentum_alert",
            "reasons": ["روند صعودی فعال", "۳h +۵.۶٪"],
        }
        first = quick_monitor._send_setup_alert(
            state, "stark-rls", 12000, setup, 1800000000
        )
        second = quick_monitor._send_setup_alert(
            state, "stark-rls", 12500, setup, 1800000100
        )
        self.assertEqual(first, "sent")
        self.assertEqual(second, "cooldown")
        self.assertEqual(send_message.call_count, 1)
        self.assertIn("هشدار روند صعودی فعال", send_message.call_args.args[0])
        self.assertIn("stark-rls", send_message.call_args.args[0])

    @patch("quick_monitor.send_bale_message", return_value={"sent": True})
    def test_successful_alert_persists_three_hourly_and_five_minute_candles(self, send_message):
        state = {}
        evidence = {
            "one_hour_candles": [{"time": n, "open": 1, "high": 2, "low": 1, "close": 2, "volume": 10} for n in range(5)],
            "five_minute_candles": [{"time": n, "open": 1, "high": 2, "low": 1, "close": 2, "volume": 10} for n in range(4)],
        }
        result = quick_monitor._send_setup_alert(
            state, "sushi-rls", 46800,
            {"stage": "momentum_alert", "reasons": ["1h +2.84%"]},
            1800000000, candle_evidence=evidence,
        )
        self.assertEqual(result, "sent")
        self.assertEqual(len(state["alert_history"]), 1)
        saved = state["alert_history"][0]
        self.assertEqual(saved["symbol"], "sushi-rls")
        self.assertEqual(saved["timestamp_utc"], 1800000000)
        self.assertEqual(len(saved["one_hour_candles"]), 3)
        self.assertEqual(len(saved["five_minute_candles"]), 3)
        self.assertEqual(saved["market_price_toman"], 46800)

if __name__ == "__main__":
    unittest.main()
