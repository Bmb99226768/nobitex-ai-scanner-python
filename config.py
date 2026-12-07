# Project configuration

MARKET = "IRT"

MIN_PRICE = 1000
MAX_PRICE = 500000

SCAN_INTERVAL_MINUTES = 60

TIMEFRAMES = ["1h", "4h"]

REQUIRE_USER_APPROVAL = True

# پایش سریع قیمت بازار (بر اساس قیمت بازار عمومی نوبیتکس)
QUICK_MONITOR_INTERVAL_MINUTES = 5
QUICK_ALERT_THRESHOLD_PERCENT = 3.0  # آستانه تغییر قیمت نسبت به snapshot قبلی
QUICK_ALERT_COOLDOWN_MINUTES = 30
ALERT_HISTORY_LIMIT = 5000
