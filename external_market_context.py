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


def _decorate_source_data(data, fallback_timestamp, now_ts):
    if not isinstance(data, dict):
        return None
    result = dict(data)
    fetched_at = int(result.get("fetched_at_utc") or fallback_timestamp or 0)
    age = max(0, now_ts - fetched_at) if fetched_at else None
    result["fetched_at_utc"] = fetched_at or None
    result["age_seconds"] = age
    result["stale"] = age is None or age > MAX_STALE_SECONDS
    return result


def refresh_global_market_context(previous=None, now_ts=None, session=None, force=False):
    """Refresh each provider independently; never let one fresh source hide another stale source."""
    now_ts = int(now_ts if now_ts is not None else time.time())
    session = session or requests
    previous = previous if isinstance(previous, dict) else {}
    previous_timestamp = int(previous.get("timestamp_utc", 0) or 0)
    result = {
        "timestamp_utc": previous_timestamp,
        "cache_hit": True,
        "fear_greed": None,
        "global_market": None,
        "errors": {},
    }

    for key, fetcher in (
        ("fear_greed", _fetch_fear_greed),
        ("global_market", _fetch_global_market),
    ):
        old_data = previous.get(key)
        old_data = old_data if isinstance(old_data, dict) else None
        old_fetched_at = int(
            (old_data or {}).get("fetched_at_utc") or previous_timestamp or 0
        )
        old_age = now_ts - old_fetched_at if old_fetched_at else None
        can_use_cache = (
            not force and old_data is not None
            and old_age is not None and 0 <= old_age < CACHE_TTL_SECONDS
        )

        if can_use_cache:
            data = old_data
        else:
            result["cache_hit"] = False
            try:
                data = fetcher(session)
                data["fetched_at_utc"] = now_ts
            except (
                requests.RequestException, ValueError, TypeError,
                KeyError, AttributeError,
            ) as error:
                result["errors"][key] = str(error)[:240]
                data = old_data

        result[key] = _decorate_source_data(data, previous_timestamp, now_ts)

    available = [
        result[key] for key in ("fear_greed", "global_market")
        if isinstance(result[key], dict)
    ]
    timestamps = [
        item["fetched_at_utc"] for item in available
        if item.get("fetched_at_utc") is not None
    ]
    result["timestamp_utc"] = max(timestamps) if timestamps else previous_timestamp
    result["age_seconds"] = max(
        (item["age_seconds"] for item in available if item.get("age_seconds") is not None),
        default=None,
    )
    result["stale"] = not available or any(item["stale"] for item in available)
    result["status"] = (
        "ok" if not result["errors"] and len(available) == 2
        else ("partial" if available else "unavailable")
    )
    return result


def format_global_market_context(context):
    """Compact Persian-ready text; explicitly mark partial and stale provider data."""
    if not isinstance(context, dict):
        return ""
    parts = []
    fear = context.get("fear_greed")
    if isinstance(fear, dict):
        suffix = " (قدیمی)" if fear.get("stale") else ""
        parts.append(
            f"ترس و طمع جهانی: {fear.get('value', '؟')}/۱۰۰ "
            f"({fear.get('classification', 'نامشخص')}){suffix}"
        )
    global_market = context.get("global_market")
    if isinstance(global_market, dict):
        dominance = global_market.get("bitcoin_dominance_percent")
        if dominance is not None:
            suffix = " (قدیمی)" if global_market.get("stale") else ""
            parts.append(f"دامیننس بیت‌کوین: {dominance}٪{suffix}")
    if context.get("errors"):
        parts.append("بخشی از داده‌های جهانی دریافت نشد")
    return "؛ ".join(parts)
