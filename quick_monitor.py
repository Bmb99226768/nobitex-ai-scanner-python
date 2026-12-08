"""پایش پنج‌دقیقه‌ای بازارهای تومانی؛ هشدار موج صعودی و BUY، بدون سفارش خودکار."""
import math
import os
import time

from bot_state import STATE_DIR, load_state, save_state, now_record, to_persian_digits
from data.market_data import get_toman_market_stats, get_market_candles
from intraday_engine import (
    candles_from_udf,
    aggregate_candles,
    calculate_features,
    evaluate_early_setup,
    analyze_price_wave,
)
from notifications import send_bale_message
from market_context import summarize_market_breadth
from external_market_context import refresh_global_market_context, format_global_market_context

STATE_FILE = "quick_monitor_state.json"
REQUEST_DELAY_SECONDS = 1.0
CANDLE_COUNT = 190
MIN_CANDLES_5M = 60


def _log_state_file_status(label):
    """گزارش امن وجود و اندازه فایل وضعیت، بدون چاپ محتوای آن."""
    path = STATE_DIR / STATE_FILE
    backup_path = path.with_suffix(path.suffix + ".bak")
    size = path.stat().st_size if path.exists() else 0
    backup_size = backup_path.stat().st_size if backup_path.exists() else 0
    print(
        f"[STATE_DIAG] {label}: state_exists={path.exists()}, "
        f"state_bytes={size}, backup_exists={backup_path.exists()}, "
        f"backup_bytes={backup_size}"
    )


def _log_state_diagnostics(label, state, now_ts=None):
    """گزارش تعداد و سن سوابق ضدتکرار؛ بدون نمایش هیچ داده محرمانه."""
    sent = state.get("sent_alerts", {})
    if not isinstance(sent, dict):
        sent = {}
    recent = state.get("recent_bale_alerts", [])
    if not isinstance(recent, list):
        recent = []
    alert_history = state.get("alert_history", [])
    if not isinstance(alert_history, list):
        alert_history = []

    print(
        f"[STATE_DIAG] {label}: sent_alert_keys={len(sent)}, "
        f"recent_bale_alerts={len(recent)}, alert_history_items={len(alert_history)}"
    )
    if now_ts is not None and sent:
        latest = sorted(
            (
                (str(key), int(value or 0))
                for key, value in sent.items()
                if isinstance(value, (int, float)) or str(value).isdigit()
            ),
            key=lambda item: item[1],
            reverse=True,
        )[:10]
        for key, timestamp in latest:
            age_minutes = max(0, int((now_ts - timestamp) / 60))
            print(f"[STATE_DIAG] last_sent key={key} age_minutes={age_minutes}")


def _fa_number(value, decimals=0, signed=False):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "نامشخص"
    if not math.isfinite(number):
        return "نامشخص"
    rendered = f"{number:,.{max(0, int(decimals))}f}"
    if signed and number > 0:
        rendered = "+" + rendered
    return to_persian_digits(rendered)


def _format_message(event):
    """سازگاری قالب قدیمی برای تست‌ها؛ این مسیر دیگر اعلان تولید نمی‌کند."""
    symbol = event.get("symbol", "نامشخص")
    price = event.get("current_price_toman", event.get("price_toman", 0))
    elapsed = int(event.get("elapsed_seconds", 0) or 0) // 60
    iran_time = event.get("datetime_tehran_fa") or to_persian_digits(
        event.get("time_tehran", "زمان نامشخص")
    )
    title = "⚠️ هشدار جهش قیمت" if event.get("alert_type") == "جهش" else "⚠️ هشدار ریزش قیمت"
    return (
        f"{title}\nارز: {symbol}\nقیمت فعلی: {_fa_number(price)} تومان\n"
        f"تغییر قیمت: {_fa_number(event.get('change_percent'), 2, signed=True)}٪\n"
        f"فاصله دو snapshot: {_fa_number(elapsed)} دقیقه\n"
        f"زمان ایران: {iran_time}\n"
        "این پیام صرفاً هشدار پایش بازار است؛ به‌تنهایی سیگنال خرید یا فروش نیست."
    )


def _udf_symbol(market_symbol):
    """تبدیل نماد بازار تومانی نوبیتکس به نماد UDF."""
    if not isinstance(market_symbol, str):
        return None
    suffix = "-rls"
    if not market_symbol.lower().endswith(suffix):
        return None
    base = market_symbol[:-len(suffix)]
    return base.upper() + "IRT" if base.isalnum() else None


def _eligible_markets(markets):
    result = []
    for symbol, item in (markets or {}).items():
        if not isinstance(item, dict) or item.get("is_closed"):
            continue
        udf_symbol = _udf_symbol(symbol)
        try:
            price = float(item.get("last_price_toman"))
        except (TypeError, ValueError):
            continue
        if udf_symbol and 1000 < price < 500000:
            result.append((symbol, udf_symbol, price))
    return result


def _select_candle_candidates(eligible, state, now_ts):
    """Update all-market price snapshots and return only symbols needing candles."""
    snapshots = state.setdefault("market_snapshots", {})
    features = state.setdefault("features", {})
    # Consume transient market stats immediately so they never leak into saved state.
    market_stats = state.pop("_current_market_stats", {})
    candidates = []

    for symbol, udf_symbol, price in eligible:
        previous = snapshots.get(symbol, [])
        if not isinstance(previous, list):
            previous = []
        previous = [
            item for item in previous
            if isinstance(item, dict)
            and isinstance(item.get("timestamp_utc"), (int, float))
            and isinstance(item.get("price_toman"), (int, float))
            and item.get("price_toman", 0) > 0
        ][-14:]

        market = market_stats.get(symbol, {})
        try:
            day_change = float(market.get("day_change_percent", 0) or 0)
        except (TypeError, ValueError):
            day_change = 0.0

        should_scan = (not previous and day_change >= 1.5)
        if previous:
            last = previous[-1]
            elapsed = max(0, now_ts - int(last["timestamp_utc"]))
            old_price = float(last["price_toman"])
            price_change = (price / old_price - 1) * 100 if old_price > 0 else 0
            day_change_delta = day_change - float(last.get("day_change_percent", day_change))

            # Sensitive first-pass triggers. The candle engine remains the
            # authority for momentum/BUY; these thresholds only select data.
            should_scan = (
                price_change >= 0.55
                or price_change <= -1.00
                or day_change_delta >= 0.45
                or day_change_delta <= -0.90
            )

            # A one-hour cumulative move can be gradual and miss the single
            # interval threshold, so compare against the oldest recent sample.
            one_hour_base = next(
                (
                    item for item in previous
                    if 3000 <= now_ts - int(item["timestamp_utc"]) <= 5400
                ),
                None,
            )
            if one_hour_base:
                base_price = float(one_hour_base["price_toman"])
                if base_price > 0 and (price / base_price - 1) * 100 >= 1.0:
                    should_scan = True

            # Revisit a forming setup for up to one hour even if price pauses.
            last_feature = features.get(symbol, {})
            setup = last_feature.get("setup", {}) if isinstance(last_feature, dict) else {}
            feature_time = int(last_feature.get("timestamp_utc", 0) or 0) if isinstance(last_feature, dict) else 0
            if setup.get("stage") == "forming" and 0 <= now_ts - feature_time <= 3600:
                should_scan = True

            # Early recovery: after a recent pullback, a smaller bounce merits
            # a candle check so the existing correction/recovery logic can run.
            recent_prices = [float(item["price_toman"]) for item in previous[-4:]]
            if len(recent_prices) >= 2:
                peak = max(recent_prices[:-1])
                trough = min(recent_prices)
                if peak > 0 and trough <= peak * 0.99 and price >= recent_prices[-1] * 1.003:
                    should_scan = True

        # Append every market's quote, whether or not candles are requested.
        previous.append({
            "timestamp_utc": now_ts,
            "price_toman": price,
            "day_change_percent": day_change,
        })
        snapshots[symbol] = previous[-14:]

        if should_scan:
            candidates.append((symbol, udf_symbol, price))

    # Drop delisted/out-of-filter markets to keep persisted state bounded.
    eligible_symbols = {item[0] for item in eligible}
    for symbol in list(snapshots):
        if symbol not in eligible_symbols:
            snapshots.pop(symbol, None)

    return candidates


def _send_setup_alert(state, symbol, price, setup, now_ts, candle_evidence=None, market_context=None):
    """Send only rare, fully confirmed alerts; weak WATCH setups stay in saved state."""
    if os.getenv("QUICK_MONITOR_DISABLE_NOTIFICATIONS", "").strip().lower() in {"1", "true", "yes"}:
        return "disabled"
    stage = setup.get("stage")
    if stage not in {"momentum_alert", "buy_confirmed"}:
        return "not_alertable"

    # Momentum alerts and strict entry confirmations have separate cooldowns.
    alert_key = f"{symbol}:{stage}"
    history = state.setdefault("sent_alerts", {})
    last_sent = int(history.get(alert_key, 0) or 0)
    if now_ts - last_sent < 2 * 60 * 60:
        return "cooldown"

    # A generous cap prevents floods without suppressing most independent candidates.
    recent = state.setdefault("recent_bale_alerts", [])
    recent = [int(ts) for ts in recent if now_ts - int(ts) < 6 * 60 * 60]
    state["recent_bale_alerts"] = recent
    if len(recent) >= 12:
        return "global_cooldown"

    reasons = setup.get("reasons") or []
    if stage == "momentum_alert":
        title = "🚀 هشدار روند صعودی فعال"
        confirmation = "رشد قابل‌توجه در جریان است؛ ارز برای ادامه حرکت زیر نظر گرفته شده"
    else:
        title = "🟢 فرصت صعودی با تأیید چندتایم‌فریمی"
        confirmation = "ساختار ۵، ۱۵ دقیقه و زمینه ۱ و ۴ ساعت تأیید شده"
    message = (
        f"{title}\n"
        f"ارز: {symbol}\n"
        f"قیمت فعلی: {_fa_number(price)} تومان\n"
        f"وضعیت: {confirmation}\n"
        f"نشانه‌ها: {'؛ '.join(reasons[:4])}\n"
        + (f"زمینه کلی بازار نوبیتکس: {market_context.get('label_fa')} "
           f"(مثبت: {_fa_number(market_context.get('advancing'))}، "
           f"منفی: {_fa_number(market_context.get('declining'))}، "
           f"میانه تغییر روزانه: {_fa_number(market_context.get('median_day_change_percent'), 2, signed=True)}٪)\n"
           if isinstance(market_context, dict) and market_context.get('sample_count', 0) else "")
        + (f"وضعیت بازار جهانی: {format_global_market_context(market_context.get('global'))}\n"
           if isinstance(market_context, dict) and format_global_market_context(market_context.get('global')) else "")
        + "این هشدار برای از دست نرفتن حرکت بازار است؛ به‌تنهایی دستور خرید نیست."
    )
    result = send_bale_message(message)
    if result.get("sent"):
        history[alert_key] = now_ts
        state["recent_bale_alerts"].append(now_ts)
        state["last_bale_alert_run"] = now_ts

        # Keep a compact, timestamped audit snapshot for later alert-quality review.
        evidence = candle_evidence if isinstance(candle_evidence, dict) else {}
        alert_history = state.setdefault("alert_history", [])
        alert_history.append({
            "timestamp_utc": now_ts,
            "symbol": symbol,
            "stage": stage,
            "market_price_toman": price,
            "reasons": list(reasons[:6]),
            "one_hour_candles": list(evidence.get("one_hour_candles") or [])[-3:],
            "five_minute_candles": list(evidence.get("five_minute_candles") or [])[-3:],
        })
        state["alert_history"] = alert_history[-300:]

        # Checkpoint immediately after a confirmed Bale delivery. The workflow
        # also persists this file with an always() step if a later scan fails.
        try:
            save_state(STATE_FILE, state)
        except Exception as error:
            print(f"هشدار: ذخیره فوری سابقه اعلان ناموفق بود؛ ذخیره نهایی دوباره تلاش می‌شود: {error}")

        return "sent"

    warning_at = int(state.get("last_bale_warning_at", 0) or 0)
    if now_ts - warning_at >= 6 * 60 * 60:
        print(f"ارسال اعلان بله انجام نشد: {result.get('reason', 'علت نامشخص')}")
        state["last_bale_warning_at"] = now_ts
    return "failed"




def run_quick_monitor():
    """پایش قیمت همه بازارها و تحلیل کندلی فقط برای نمادهای دارای حرکت اولیه."""
    print("\nپایش snapshot قیمت بازارهای تومانی نوبیتکس")
    started = time.monotonic()
    markets = get_toman_market_stats()
    if not markets:
        print("خطا: دریافت آمار بازار ناموفق بود؛ وضعیت قبلی حفظ شد.")
        return 1

    _log_state_file_status("before_load")
    state = load_state(STATE_FILE, {
        "features": {},
        "feature_history": {},
        "pending_notifications": [],
    })
    if not isinstance(state, dict):
        state = {}
    state.setdefault("features", {})
    state.setdefault("feature_history", {})
    state.setdefault("sent_alerts", {})

    now = now_record()
    now_ts = int(now["timestamp_utc"])
    _log_state_diagnostics("after_load", state, now_ts)
    eligible = _eligible_markets(markets)
    market_context = summarize_market_breadth(eligible, markets, now_ts)
    global_context = refresh_global_market_context(
        previous=state.get("global_market_context"), now_ts=now_ts
    )
    state["global_market_context"] = global_context
    market_context["global"] = global_context
    # Optional smoke-test limit; unset in production so every eligible market is scanned.
    try:
        market_limit = int(os.getenv("QUICK_MONITOR_MARKET_LIMIT", "0"))
    except ValueError:
        market_limit = 0
    if market_limit > 0:
        eligible = eligible[:market_limit]
    # Capture every eligible market from the single stats response, then spend
    # candle requests only on symbols whose snapshots show an emerging move.
    state["_current_market_stats"] = markets
    candidates = _select_candle_candidates(eligible, state, now_ts)
    state.pop("_current_market_stats", None)
    success = insufficient = failed = forming = higher_timeframe_requests = 0
    sent_alerts_count = 0
    status_counts = {"ok": 0, "no_data": 0, "exception": 0}

    for index, (symbol, udf_symbol, price) in enumerate(candidates):
        try:
            payload = get_market_candles(
                symbol=udf_symbol, timeframe="5", count=CANDLE_COUNT
            )
            if not payload:
                failed += 1
                status_counts["no_data"] += 1
            else:
                candles5 = candles_from_udf(payload, now_ts, 300)
                if len(candles5) < MIN_CANDLES_5M:
                    insufficient += 1
                else:
                    candles15 = aggregate_candles(candles5)
                    five = calculate_features(candles5, expected_interval_seconds=300)
                    fifteen = calculate_features(candles15, expected_interval_seconds=900)
                    wave = analyze_price_wave(candles5)
                    setup = evaluate_early_setup(
                        five, fifteen, price_wave=wave
                    )
                    hourly = {}
                    four_hour = {}
                    hourly_saved = {}
                    four_hour_saved = {}

                    # Higher-timeframe requests are made only for early candidates,
                    # including a detected rise-pullback-early-recovery pattern.
                    if setup.get("stage") == "forming":
                        higher_timeframe_requests += 2
                        hourly_payload = get_market_candles(
                            symbol=udf_symbol, timeframe="60", count=CANDLE_COUNT
                        )
                        four_hour_payload = get_market_candles(
                            symbol=udf_symbol, timeframe="240", count=CANDLE_COUNT
                        )
                        hourly_candles = candles_from_udf(hourly_payload, now_ts, 3600)
                        four_hour_candles = candles_from_udf(four_hour_payload, now_ts, 14400)
                        hourly = calculate_features(hourly_candles, expected_interval_seconds=3600)
                        four_hour = calculate_features(four_hour_candles, expected_interval_seconds=14400)
                        setup = evaluate_early_setup(five, fifteen, hourly, four_hour, live_price=price, price_wave=wave)
                        hourly_saved = {k: v for k, v in hourly.items() if k != "recent_candles"}
                        four_hour_saved = {k: v for k, v in four_hour.items() if k != "recent_candles"}

                    five_saved = {k: v for k, v in five.items() if k != "recent_candles"}
                    fifteen_saved = {k: v for k, v in fifteen.items() if k != "recent_candles"}
                    snapshot = {
                        "timestamp_utc": now_ts,
                        "symbol": symbol,
                        "market_price_toman": price,
                        "five_minute": five_saved,
                        "fifteen_minute": fifteen_saved,
                        "one_hour": hourly_saved,
                        "four_hour": four_hour_saved,
                        "setup": setup,
                        "price_wave": wave,
                    }
                    state["features"][symbol] = snapshot
                    # موج‌ها و اصلاح‌ها فقط در حافظه ثبت می‌شوند.
                    # اعلان بله فقط برای فرصت ورودِ تأییدشده مجاز است.
                    alert_result = _send_setup_alert(
                        state, symbol, price, setup, now_ts,
                        candle_evidence={
                            "one_hour_candles": (hourly.get("recent_candles") or [])[-3:],
                            "five_minute_candles": (five.get("recent_candles") or [])[-3:],
                        },
                        market_context=market_context,
                    )
                    if alert_result == "sent":
                        sent_alerts_count += 1
                        print(f"اعلان بله ارسال شد: {symbol} ({wave.get('stage')}/{setup.get('stage')})")
                    history = state["feature_history"].setdefault(symbol, [])
                    candle_time = five_saved.get("candle_time")
                    if not history or history[-1].get("five_minute", {}).get("candle_time") != candle_time:
                        history.append(snapshot)
                        state["feature_history"][symbol] = history[-36:]
                    success += 1
                    status_counts["ok"] += 1
                    if setup.get("stage") == "forming":
                        forming += 1
        except Exception as error:
            failed += 1
            status_counts["exception"] += 1
            print(f"خطای پردازش {symbol}: {error}")

        if index + 1 < len(candidates):
            time.sleep(REQUEST_DELAY_SECONDS)

    state["last_run"] = now
    state["pending_notifications"] = []
    elapsed = round(time.monotonic() - started, 2)
    state["scan_metrics"] = {
        "timestamp_utc": now_ts,
        "eligible_markets": len(eligible),
        "market_breadth": {key: value for key, value in market_context.items() if key != "global"},
        "global_market_context": global_context,
        "candidate_markets": len(candidates),
        "successful_candle_scans": success,
        "insufficient_data": insufficient,
        "failed_requests_or_processing": failed,
        "forming_setups": forming,
        "elapsed_seconds": elapsed,
        "market_stats_requests": 1,
        "base_requests_per_market": 0,
        "higher_timeframe_requests": higher_timeframe_requests,
        "total_candle_requests": len(candidates) + higher_timeframe_requests,
        "request_status_counts": status_counts,
    }
    save_state(STATE_FILE, state)
    _log_state_file_status("after_save")
    _log_state_diagnostics("after_save", state, now_ts)

    print(f"بازار واجد شرایط و پایش قیمت‌شده: {len(eligible)}")
    print(f"بازارهای انتخاب‌شده برای تحلیل کندلی: {len(candidates)}")
    print(f"اسکن موفق: {success} | داده ناکافی: {insufficient} | خطا: {failed}")
    print(f"فرصت‌های در حال شکل‌گیری پس از بررسی تایم‌فریم بالاتر: {forming}")
    print(f"اعلان‌های بله ارسال‌شده در این اجرا: {sent_alerts_count}")
    print(f"زمان کل اجرا: {elapsed} ثانیه")
    print("این پایش فقط هشدار تحلیلی می‌فرستد و هیچ سفارش خرید یا فروشی ثبت نمی‌کند.")
    return 0 if success or not candidates else 1


if __name__ == "__main__":
    raise SystemExit(run_quick_monitor())
