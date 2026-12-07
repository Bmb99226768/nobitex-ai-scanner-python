"""داده‌های کلان بازار جهانی؛ صرفاً زمینه کمکی و نه سیگنال معامله."""
import time
import requests

FEAR_GREED_URL = "https://api.alternative.me/fng/"
GLOBAL_MARKET_URL = "https://api.coinpaprika.com/v1/global"
CACHE_TTL_SECONDS = 15 * 60
MAX_STALE_SECONDS = 6 * 60 * 60
REQUEST_TIMEOUT_SECONDS = 8


def _safe_float(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or abs(number) == float("inf"):
        return None
    return number


def _fetch_fear_greed(session):
    response = session.get(
        FEAR_GREED_URL,
        params={"limit": 1, "format": "json"},
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    payload = response.json()
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        raise ValueError("ساختار پاسخ Fear & Greed معتبر نیست")
    value = _safe_float(rows[0].get("value"))
    if value is None or not 0 <= value <= 100:
        raise ValueError("مقدار Fear & Greed خارج از محدوده است")
    return {
        "value": round(value, 1),
        "classification": str(rows[0].get("value_classification") or "نامشخص"),
        "source": "Alternative.me",
    }


def _fetch_global_market(session):
    response = session.get(GLOBAL_MARKET_URL, timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("ساختار پاسخ بازار جهانی معتبر نیست")
    dominance = _safe_float(payload.get("bitcoin_dominance_percentage"))
    market_cap = _safe_float(payload.get("market_cap_usd"))
    volume = _safe_float(payload.get("volume_24h_usd"))
    if dominance is None or not 0 <= dominance <= 100:
        raise ValueError("درصد دامیننس بیت‌کوین معتبر نیست")
    return {
        "bitcoin_dominance_percent": round(dominance, 2),
        "total_market_cap_usd": market_cap,
        "total_volume_24h_usd": volume,
        "source": "CoinPaprika",
    }


def refresh_global_market_context(previous=None, now_ts=None, session=None, force=False):
    """Refresh at most every 15m; retain last good values briefly on provider errors."""
    now_ts = int(now_ts if now_ts is not None else time.time())
    session = session or requests
    previous = previous if isinstance(previous, dict) else {}
    previous_timestamp = int(previous.get("timestamp_utc", 0) or 0)
    if not force and previous_timestamp and 0 <= now_ts - previous_timestamp < CACHE_TTL_SECONDS:
        cached = dict(previous)
        cached["cache_hit"] = True
        cached["age_seconds"] = now_ts - previous_timestamp
        cached["stale"] = cached["age_seconds"] > MAX_STALE_SECONDS
        return cached

    result = {
        "timestamp_utc": now_ts,
        "cache_hit": False,
        "fear_greed": previous.get("fear_greed"),
        "global_market": previous.get("global_market"),
        "errors": {},
    }
    fresh_data = False
    for key, fetcher in (
        ("fear_greed", _fetch_fear_greed),
        ("global_market", _fetch_global_market),
    ):
        try:
            result[key] = fetcher(session)
            fresh_data = True
        except (requests.RequestException, ValueError, TypeError, KeyError, AttributeError) as error:
            result["errors"][key] = str(error)[:240]

    has_data = bool(result["fear_greed"] or result["global_market"])
    result["status"] = "ok" if not result["errors"] else ("partial" if has_data else "unavailable")
    # Advance the cache clock only if at least one provider returned fresh data.
    if not fresh_data:
        result["timestamp_utc"] = previous_timestamp
    result["age_seconds"] = 0 if fresh_data else (now_ts - previous_timestamp if previous_timestamp else None)
    result["stale"] = bool(not fresh_data and (not previous_timestamp or now_ts - previous_timestamp > MAX_STALE_SECONDS))
    return result


def format_global_market_context(context):
    """Compact Persian-ready text; empty string when no usable data exists."""
    if not isinstance(context, dict):
        return ""
    parts = []
    fear = context.get("fear_greed")
    if isinstance(fear, dict):
        parts.append(
            f"ترس و طمع جهانی: {fear.get('value', '؟')}/۱۰۰ ({fear.get('classification', 'نامشخص')})"
        )
    global_market = context.get("global_market")
    if isinstance(global_market, dict):
        dominance = global_market.get("bitcoin_dominance_percent")
        if dominance is not None:
            parts.append(f"دامیننس بیت‌کوین: {dominance}٪")
    if not parts:
        return ""
    freshness = " (داده ذخیره‌شده/قدیمی)" if context.get("stale") else ""
    return "؛ ".join(parts) + freshness
