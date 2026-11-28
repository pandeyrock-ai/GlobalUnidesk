"""Cal.com API v2: list free slots and create bookings."""
from datetime import datetime, timedelta, timezone

import httpx

from . import config

BASE = "https://api.cal.com/v2"


def enabled() -> bool:
    return bool(config.CALCOM_API_KEY and config.CALCOM_EVENT_TYPE_ID)


async def get_slots(date_from: str, days: int = 3) -> dict:
    """date_from: YYYY-MM-DD. Returns {date: [iso start times]}."""
    start = datetime.fromisoformat(date_from).date()
    end = start + timedelta(days=max(1, min(days, 14)))
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get(f"{BASE}/slots", params={
            "eventTypeId": config.CALCOM_EVENT_TYPE_ID, "start": start.isoformat(),
            "end": end.isoformat(), "timeZone": config.TIMEZONE},
            headers={"Authorization": f"Bearer {config.CALCOM_API_KEY}", "cal-api-version": "2024-09-04"})
        r.raise_for_status()
    data = r.json().get("data", {})
    return {d: [s["start"] if isinstance(s, dict) else s for s in slots][:8] for d, slots in data.items()}


async def create_booking(start_iso: str, name: str, email: str, phone: str) -> dict:
    start = datetime.fromisoformat(start_iso.replace("Z", "+00:00")).astimezone(timezone.utc)
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(f"{BASE}/bookings", json={
            "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "eventTypeId": int(config.CALCOM_EVENT_TYPE_ID),
            "attendee": {"name": name, "email": email, "timeZone": config.TIMEZONE,
                         "phoneNumber": f"+{phone.lstrip('+')}"}},
            headers={"Authorization": f"Bearer {config.CALCOM_API_KEY}", "cal-api-version": "2024-08-13"})
        r.raise_for_status()
    b = r.json().get("data", {})
    return {"uid": b.get("uid"), "start": b.get("start"), "status": b.get("status")}
