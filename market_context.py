"""خلاصه پهنای بازار نوبیتکس؛ زمینه کمکی است و سیگنال خرید/فروش نیست."""
import math
import statistics


def summarize_market_breadth(eligible, market_stats, timestamp_utc=None):
    """Summarize advancing/declining eligible Toman markets from one stats snapshot."""
    changes = []
    for row in eligible or []:
        if not isinstance(row, (tuple, list)) or not row:
            continue
        symbol = row[0]
        item = (market_stats or {}).get(symbol, {})
        if not isinstance(item, dict) or item.get("is_closed"):
            continue
        try:
            price = float(row[2])
            change = float(item.get("day_change_percent"))
        except (TypeError, ValueError, IndexError):
            continue
        if not math.isfinite(price) or price <= 0 or not math.isfinite(change):
            continue
        changes.append(change)

    total = len(changes)
    advancing = sum(value > 0.15 for value in changes)
    declining = sum(value < -0.15 for value in changes)
    unchanged = total - advancing - declining
    advance_percent = (advancing / total * 100) if total else None
    median_change = statistics.median(changes) if changes else None

    if total == 0:
        label, label_fa = "unknown", "داده کافی نیست"
    elif advance_percent >= 60 and median_change >= 0.30:
        label, label_fa = "broad_up", "غلبه نمادهای مثبت"
    elif advance_percent <= 40 and median_change <= -0.30:
        label, label_fa = "broad_down", "غلبه نمادهای منفی"
    else:
        label, label_fa = "mixed", "بازار دوگانه و بدون جهت غالب"

    return {
        "timestamp_utc": int(timestamp_utc) if timestamp_utc is not None else None,
        "source": "Nobitex /market/stats",
        "sample_count": total,
        "advancing": advancing,
        "declining": declining,
        "unchanged": unchanged,
        "advance_percent": round(advance_percent, 2) if advance_percent is not None else None,
        "median_day_change_percent": round(median_change, 3) if median_change is not None else None,
        "label": label,
        "label_fa": label_fa,
    }
