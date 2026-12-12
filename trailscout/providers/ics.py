"""Busy times from a calendar file (.ics), for the run window.

The page strips event titles, places, notes and people from the file before it
sends it (web/static/app.js), so only times arrive here. They're read in memory
and never stored: the page keeps the result in the browser.

Returns the busy times before 12:00 for each of the next `days` days, in the
runner's time zone. Skipped: all-day events, events marked free, cancelled
events. Repeating events are expanded (RRULE, RDATE, EXDATE and moved ones).

Usage:
    from trailscout.providers.ics import busy_mornings
    busy_mornings(text, "America/Denver", date(2026, 12, 11))
    # {"2026-12-14": [{"start": "08:30", "end": "09:15"}], ...}
"""

from __future__ import annotations

import itertools
import os
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events

MORNING_END = time(12, 0)
MAX_EVENTS = 5000          # events in one file
MAX_OCCURRENCES = 5000     # events looked at once repeats are expanded
MAX_PER_DAY = 30
TOO_OFTEN = {"SECONDLY", "MINUTELY", "HOURLY"}   # not calendar events; such a rule is ignored


class CalendarError(ValueError):
    """The file can't be read as a calendar. The message is for the runner."""


def local_zone_name() -> str:
    """This machine's time zone: TZ, else where /etc/localtime points, else UTC."""
    name = os.environ.get("TZ", "").lstrip(":")
    if name:
        return name
    target = os.path.realpath("/etc/localtime")
    return target.split("zoneinfo/", 1)[1] if "zoneinfo/" in target else "UTC"


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except Exception:
        raise CalendarError(f"Unknown time zone “{name[:40]}”.") from None


def _local(value: datetime | date, tz: ZoneInfo) -> datetime | None:
    if not isinstance(value, datetime):
        return None                                    # an all-day event
    return value.replace(tzinfo=tz) if value.tzinfo is None else value.astimezone(tz)


def _end(event, start: datetime, tz: ZoneInfo) -> datetime:
    if event.get("DTEND") is not None:
        end = _local(event["DTEND"].dt, tz)
        if end is not None:
            return end
    if event.get("DURATION") is not None:
        return start + event["DURATION"].dt
    return start


def _merge(blocks: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    out: list[tuple[datetime, datetime]] = []
    for start, end in sorted(blocks):
        if out and start <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def busy_mornings(text: str, tz: str, first: date, days: int = 14) -> dict[str, list[dict]]:
    """Busy times before 12:00 on first .. first + days - 1, keyed by ISO date."""
    where = zone(tz)
    try:
        calendar = icalendar.Calendar.from_ical(text)
    except Exception:
        raise CalendarError("That doesn't look like a calendar file (.ics).") from None
    events = calendar.walk("VEVENT")
    if len(events) > MAX_EVENTS:
        raise CalendarError(f"That calendar has more than {MAX_EVENTS} events. Export a shorter range.")
    for event in events:
        rule = event.get("RRULE")
        if rule is not None and str((rule.get("FREQ") or [""])[0]).upper() in TOO_OFTEN:
            del event["RRULE"]

    begin = datetime.combine(first, time(0), where)
    stop = begin + timedelta(days=days)
    by_day: dict[date, list[tuple[datetime, datetime]]] = {}
    try:
        found = recurring_ical_events.of(calendar).between(begin, stop)
    except Exception:
        raise CalendarError("Some events in that calendar couldn't be read.") from None
    for event in itertools.islice(found, MAX_OCCURRENCES):
        if str(event.get("TRANSP", "")).upper() == "TRANSPARENT" or str(event.get("STATUS", "")).upper() == "CANCELLED":
            continue
        start = _local(event["DTSTART"].dt, where) if event.get("DTSTART") is not None else None
        if start is None:
            continue
        end = _end(event, start, where)
        day = max(start.date(), first)
        while day <= end.date() and day < first + timedelta(days=days):
            morning_start = datetime.combine(day, time(0), where)
            morning_end = datetime.combine(day, MORNING_END, where)
            lo, hi = max(start, morning_start), min(end, morning_end)
            if lo < hi:
                by_day.setdefault(day, []).append((lo, hi))
            day += timedelta(days=1)

    return {d.isoformat(): [{"start": f"{s:%H:%M}", "end": f"{e:%H:%M}"} for s, e in _merge(blocks)[:MAX_PER_DAY]]
            for d, blocks in sorted(by_day.items())}
