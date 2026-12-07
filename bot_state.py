
import json
import os
import shutil
import tempfile

from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import jdatetime


# مسیر ذخیره‌سازی وضعیت ربات
STATE_DIR = Path(os.getenv("BOT_STATE_DIR", "data/state"))

# منطقه زمانی ایران
TEHRAN = ZoneInfo("Asia/Tehran")

# حداکثر تعداد سوابق تاریخچه
HISTORY_LIMIT = 5000


def to_persian_digits(value):
    """تبدیل اعداد انگلیسی به فارسی در متن‌های نمایشی."""
    english = "0123456789"
    persian = "۰۱۲۳۴۵۶۷۸۹"
    return str(value).translate(str.maketrans(english, persian))


def now_record():
    """تولید اطلاعات زمانی استاندارد و شمسی."""
    utc_now = datetime.now(timezone.utc)
    tehran_now = utc_now.astimezone(TEHRAN)

    jalali_now = jdatetime.datetime.fromgregorian(
        datetime=tehran_now
    )

    return {
        "timestamp_utc": int(utc_now.timestamp()),
        "time_utc": utc_now.isoformat(timespec="seconds"),
        "time_tehran": tehran_now.isoformat(timespec="seconds"),
        "date_jalali": to_persian_digits(
            jalali_now.strftime("%Y/%m/%d")
        ),
        "time_tehran_fa": to_persian_digits(
            tehran_now.strftime("%H:%M:%S")
        ),
        "datetime_tehran_fa": to_persian_digits(
            jalali_now.strftime("%Y/%m/%d")
            + " "
            + tehran_now.strftime("%H:%M:%S")
        ),
    }


def _state_path(filename):
    """ساخت مسیر امن فایل وضعیت."""
    path = Path(filename)

    if path.is_absolute() or ".." in path.parts:
        raise ValueError("Invalid state filename")

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    return STATE_DIR / path


def load_state(filename, default=None):
    """خواندن وضعیت با امکان بازیابی از نسخه پشتیبان."""
    path = _state_path(filename)
    backup_path = path.with_suffix(path.suffix + ".bak")

    if default is None:
        default = {}

    if not path.exists():
        if backup_path.exists():
            try:
                with backup_path.open("r", encoding="utf-8") as file:
                    return json.load(file)
            except (OSError, json.JSONDecodeError):
                pass

        return default.copy() if isinstance(default, dict) else default

    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)

    except (OSError, json.JSONDecodeError) as primary_error:
        if backup_path.exists():
            try:
                with backup_path.open("r", encoding="utf-8") as file:
                    recovered = json.load(file)

                print(
                    f"هشدار: فایل {filename} خراب بود؛ "
                    "اطلاعات از نسخه پشتیبان بازیابی شد."
                )
                return recovered

            except (OSError, json.JSONDecodeError):
                pass

        raise RuntimeError(
            f"خواندن فایل وضعیت و نسخه پشتیبان ناموفق بود: {filename}"
        ) from primary_error


def save_state(filename, data):
    """ذخیره اتمیک اطلاعات همراه با نسخه پشتیبان."""
    path = _state_path(filename)
    backup_path = path.with_suffix(path.suffix + ".bak")

    temp_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=STATE_DIR,
            delete=False,
            suffix=".tmp",
        ) as temp_file:

            json.dump(
                data,
                temp_file,
                ensure_ascii=False,
                indent=2,
            )

            temp_file.flush()
            os.fsync(temp_file.fileno())
            temp_path = Path(temp_file.name)

        if path.exists():
            shutil.copy2(path, backup_path)

        os.replace(temp_path, path)

    finally:
        if temp_path and temp_path.exists():
            temp_path.unlink()


def append_history(state, record, limit=HISTORY_LIMIT):
    """افزودن رکورد به تاریخچه با محدودیت تعداد."""
    if not isinstance(state, dict):
        raise TypeError("State must be a dictionary")

    history = state.setdefault("history", [])

    if not isinstance(history, list):
        history = []
        state["history"] = history

    history.append(record)

    if len(history) > limit:
        state["history"] = history[-limit:]

    return state
