
"""ارسال اعلان به ربات بله."""
import os
import requests

BALE_API_BASE = "https://tapi.bale.ai/bot"


def send_bale_message(text):
    token = os.getenv("BALE_BOT_TOKEN", "").strip()
    chat_id = os.getenv("BALE_CHAT_ID", "").strip()

    if not token or not chat_id:
        return {
            "sent": False,
            "skipped": True,
            "reason": "تنظیمات بله هنوز انجام نشده است.",
        }

    if len(text) > 4000:
        text = text[:3950] + "\n… (ادامه پیام کوتاه شد)"

    url = f"{BALE_API_BASE}{token}/sendMessage"

    try:
        response = requests.post(
            url,
            json={"chat_id": chat_id, "text": text},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()

        if not isinstance(payload, dict) or payload.get("ok") is not True:
            return {
                "sent": False,
                "skipped": False,
                "reason": str(payload)[:500],
            }

        return {"sent": True, "skipped": False}

    except (requests.RequestException, ValueError) as error:
        return {
            "sent": False,
            "skipped": False,
            "reason": str(error)[:500],
        }


def send_bale_photo(caption, photo_bytes, filename="candlestick.png"):
    """ارسال تصویر نمودار به‌همراه توضیح کوتاه در بله."""
    import io

    token = os.getenv("BALE_BOT_TOKEN", "").strip()
    chat_id = os.getenv("BALE_CHAT_ID", "").strip()

    if not token or not chat_id:
        return {
            "sent": False,
            "skipped": True,
            "reason": "تنظیمات بله هنوز انجام نشده است.",
        }

    if not isinstance(photo_bytes, (bytes, bytearray)) or not photo_bytes:
        return {
            "sent": False,
            "skipped": False,
            "reason": "داده تصویر نمودار معتبر نیست.",
        }

    url = f"{BALE_API_BASE}{token}/sendPhoto"
    safe_caption = str(caption or "")
    if len(safe_caption) > 1000:
        safe_caption = safe_caption[:997] + "..."

    try:
        response = requests.post(
            url,
            data={"chat_id": chat_id, "caption": safe_caption},
            files={"photo": (filename, io.BytesIO(photo_bytes), "image/png")},
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()

        if not isinstance(payload, dict) or payload.get("ok") is not True:
            return {
                "sent": False,
                "skipped": False,
                "reason": str(payload)[:500],
            }

        return {"sent": True, "skipped": False}

    except (requests.RequestException, ValueError) as error:
        return {
            "sent": False,
            "skipped": False,
            "reason": str(error)[:500],
        }
