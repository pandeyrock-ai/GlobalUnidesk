"""Office hours: is the Noida desk open now, and when does it open next?"""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from . import config

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
HINDI_DAYS = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
OPEN, CLOSE = (time.fromisoformat(t) for t in (config.OFFICE_OPEN, config.OFFICE_CLOSE))


def now() -> datetime:
    return datetime.now(ZoneInfo(config.TIMEZONE))


def _works(day) -> bool:
    return DAYS[day.weekday()] in config.OFFICE_DAYS and day.isoformat() not in config.OFFICE_CLOSED_DATES


def is_open(at: datetime | None = None) -> bool:
    at = at or now()
    return _works(at.date()) and OPEN <= at.time() < CLOSE


def next_open(lang: str = "en", at: datetime | None = None) -> str:
    """The next opening as words, such as 'Monday 28 December at 10 am'."""
    at = at or now()
    for i in range(0, 31):
        day = at.date() + timedelta(days=i)
        if _works(day) and (i or at.time() < OPEN):
            hour = OPEN.strftime("%I:%M").lstrip("0").removesuffix(":00")
            if lang == "hi":
                return f"{HINDI_DAYS[day.weekday()]}, {day.day}/{day.month} को {hour} बजे"
            return f"{day:%A} {day.day} {day:%B} at {hour} {OPEN.strftime('%p').lower()}"
    return "the next working day" if lang == "en" else "अगले कार्य दिवस पर"
