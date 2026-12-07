import time
import requests

API_BASE_URL = "https://apiv2.nobitex.ir"

MARKET_STATS_URL = f"{API_BASE_URL}/market/stats"
CANDLES_URL = f"{API_BASE_URL}/market/udf/history"

MAX_RETRIES = 3
RETRY_BASE_SECONDS = 2
REQUEST_TIMEOUT = 20


def _request_with_retry(url, params):
    """
    تلاش مجدد محدود برای خطاهای موقت شبکه، 429 و خطاهای سرور.
    خطای 403 تکرار نمی‌شود؛ معمولاً محدودیت دسترسی است.
    """
    last_error = None

    for attempt in range(MAX_RETRIES):
        try:
            response = requests.get(
                url,
                params=params,
                timeout=REQUEST_TIMEOUT,
            )

            if response.status_code == 403:
                return response

            if response.status_code == 429 or response.status_code >= 500:
                last_error = requests.HTTPError(
                    f"HTTP {response.status_code}",
                    response=response,
                )
                if attempt < MAX_RETRIES - 1:
                    time.sleep(RETRY_BASE_SECONDS * (2 ** attempt))
                    continue

            response.raise_for_status()
            return response

        except requests.RequestException as error:
            last_error = error
            if attempt < MAX_RETRIES - 1:
                time.sleep(RETRY_BASE_SECONDS * (2 ** attempt))

    if last_error:
        raise last_error

    raise requests.RequestException("درخواست پس از تلاش‌های مجدد ناموفق بود.")


def _to_bool(value):
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "closed"}
    return False


def get_toman_market_stats():
    """دریافت بازارهای تومانی و فیلتر قیمت بین ۱۰۰۰ و ۵۰۰۰۰۰ تومان."""
    try:
        response = _request_with_retry(
            MARKET_STATS_URL,
            params={"dstCurrency": "rls"},
        )

        if response.status_code == 403:
            print("دسترسی به اطلاعات آمار بازار توسط سرور رد شد.")
            return None

        payload = response.json()

        if not isinstance(payload, dict) or payload.get("status") != "ok":
            raise ValueError("پاسخ دریافتی از بازار معتبر نیست.")

        stats = payload.get("stats", {})
        if not isinstance(stats, dict):
            raise ValueError("ساختار آمار بازار معتبر نیست.")

        markets = {}

        for symbol, data in stats.items():
            if not isinstance(symbol, str) or not symbol.endswith("-rls"):
                continue
            if not isinstance(data, dict):
                continue

            latest_irr = data.get("latest")
            if latest_irr is None:
                continue

            try:
                latest_toman = float(latest_irr) / 10
                day_change = float(data.get("dayChange", 0) or 0)
                volume_dst = float(data.get("volumeDst") or 0)
            except (TypeError, ValueError):
                continue

            if not all(
                map(
                    lambda value: value == value and abs(value) != float("inf"),
                    (latest_toman, day_change, volume_dst),
                )
            ):
                continue

            # شرط کاربر: بزرگ‌تر از ۱۰۰۰ و کوچک‌تر از ۵۰۰۰۰۰ تومان
            if 1000 < latest_toman < 500000:
                markets[symbol] = {
                    "last_price_toman": latest_toman,
                    "day_change_percent": day_change,
                    "volume_src": data.get("volumeSrc"),
                    "volume_dst_irr": volume_dst,
                    "is_closed": _to_bool(data.get("isClosed", False)),
                }

        return markets

    except requests.RequestException as error:
        print(f"خطا در دریافت اطلاعات بازار: {error}")
        return None

    except (ValueError, TypeError, AttributeError) as error:
        print(f"خطای اطلاعات بازار: {error}")
        return None


def get_market_candles(symbol, timeframe="60", count=250):
    """دریافت کندل‌های UDF با اعتبارسنجی ساختار پاسخ."""
    params = {
        "symbol": symbol,
        "resolution": timeframe,
        "to": int(time.time()),
        "countback": count,
    }

    try:
        response = _request_with_retry(CANDLES_URL, params=params)

        if response.status_code == 403:
            print(
                f"دسترسی به اطلاعات نمودار {symbol} توسط سرور رد شد."
            )
            return None

        data = response.json()

        if not isinstance(data, dict) or data.get("s") != "ok":
            print(f"اطلاعات کندل برای {symbol} در دسترس نیست.")
            return None

        required_fields = ["t", "o", "h", "l", "c", "v"]
        if not all(field in data for field in required_fields):
            print(f"ساختار اطلاعات کندل {symbol} ناقص است.")
            return None

        arrays = [data[field] for field in required_fields]
        if not all(isinstance(values, list) for values in arrays):
            print(f"ساختار آرایه‌های کندل {symbol} معتبر نیست.")
            return None

        lengths = [len(values) for values in arrays]

        if len(set(lengths)) != 1 or lengths[0] == 0:
            print(f"اطلاعات کندل {symbol} معتبر نیست.")
            return None

        return {
            "time": data["t"],
            "open": data["o"],
            "high": data["h"],
            "low": data["l"],
            "close": data["c"],
            "volume": data["v"],
        }

    except requests.RequestException as error:
        print(f"خطا در دریافت کندل {symbol}: {error}")
        return None

    except (ValueError, TypeError, KeyError, AttributeError) as error:
        print(f"خطا در پردازش اطلاعات کندل {symbol}: {error}")
        return None
