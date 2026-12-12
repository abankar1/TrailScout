"""Write data/sample-calendar.ics: a made-up calendar to try calendar import with.

It covers 1 December of the year before through 31 December of the given year
(default 2027), so it already works the month before that year starts. The times are
floating (no time zone), so they read as the same clock times wherever it's imported.

A run fits before the first event of the morning, less a 45-minute get-ready buffer
(trailscout/tools.py), so the week has a rhythm: about two hours on Mondays and
Wednesdays, 45 minutes on Tuesdays and Thursdays (school drop-off at 08:00), 90 minutes
on Fridays, and long weekend mornings. Some one-offs leave no time at all.

What's in it, to show what an import reads and skips:
  - weekday work meetings (stand-up, planning, a 1:1, a fortnightly review, a monthly
    all-hands, a quarterly planning morning) that skip holidays, a trip and a vacation
  - school drop-off on Tuesdays and Thursdays in term, Saturday soccer in spring and autumn
  - one 1:1 moved to another day and one cancelled
  - one-off mornings: a dentist, an early flight, a physical, a car service
  - all-day holidays and trips, and a farmers market marked free: an import skips these
  - one afternoon meeting, which doesn't touch the morning

Usage:
    python scripts/sample_calendar.py          # rewrite data/sample-calendar.ics for 2027
    python scripts/sample_calendar.py 2028     # the same made-up year, for 2028
    python main.py --calendar data/sample-calendar.ics
"""

from __future__ import annotations

import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "sample-calendar.ics"
STAMP = "20261212T000000Z"     # fixed, so the file only changes when its events do
DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]


def nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """The nth weekday (0 = Monday) of a month; n = -1 is the last one."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    last = date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def observed(day: date) -> date:
    """A holiday on a Saturday is taken on the Friday, on a Sunday on the Monday."""
    return day - timedelta(days=1) if day.weekday() == 5 else day + timedelta(days=1) if day.weekday() == 6 else day


def holidays(year: int) -> dict[date, str]:
    days = {
        observed(date(year - 1, 12, 25)): "Christmas Day",
        observed(date(year, 1, 1)): "New Year's Day",
        nth_weekday(year, 1, 0, 3): "Martin Luther King Jr. Day",
        nth_weekday(year, 2, 0, 3): "Presidents' Day",
        nth_weekday(year, 5, 0, -1): "Memorial Day",
        observed(date(year, 6, 19)): "Juneteenth",
        observed(date(year, 7, 4)): "Independence Day",
        nth_weekday(year, 9, 0, 1): "Labor Day",
        nth_weekday(year, 11, 3, 4): "Thanksgiving",
        observed(date(year, 12, 25)): "Christmas Day",
    }
    days[nth_weekday(year, 11, 3, 4) + timedelta(days=1)] = "Day after Thanksgiving"
    return days


def span(first: date, last: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def stamp(day: date, at: time | None = None) -> str:
    return f"{day:%Y%m%d}" if at is None else f"{datetime.combine(day, at):%Y%m%dT%H%M%S}"


class Calendar:
    def __init__(self) -> None:
        self.lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//TrailScout//Sample calendar//EN",
                      "CALSCALE:GREGORIAN", "X-WR-CALNAME:TrailScout sample calendar"]
        self.count = 0

    def event(self, title: str, day: date, start: time | None, end: time | None = None, *,
              until: date | None = None, days: str = "", rule: str = "", skip: list[date] = (),
              uid: str = "", extra: list[str] = ()) -> str:
        """Add one event; a start of None makes it all-day (end is then the last day)."""
        self.count += 1
        uid = uid or f"sample-{self.count:03d}@trailscout.fyi"
        lines = ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{STAMP}", f"SUMMARY:{title}"]
        if start is None:
            lines += [f"DTSTART;VALUE=DATE:{stamp(day)}",
                      f"DTEND;VALUE=DATE:{stamp((end or day) + timedelta(days=1))}"]
        else:
            lines += [f"DTSTART:{stamp(day, start)}", f"DTEND:{stamp(day, end)}"]
        if rule or days:
            parts = [rule or "FREQ=WEEKLY"] + ([f"BYDAY={days}"] if days else [])
            if until:
                parts.append(f"UNTIL={stamp(until, time(23, 59, 59))}")
            lines.append("RRULE:" + ";".join(parts))
            on = {DAYS.index(d[-2:]) for d in (days or "").split(",") if d}
            lines += [f"EXDATE:{stamp(d, start)}" for d in sorted(set(skip))
                      if day <= d <= (until or d) and (not on or d.weekday() in on)]
        self.lines += lines + list(extra) + ["END:VEVENT"]
        return uid

    def moved(self, uid: str, was: datetime, day: date, start: time, end: time) -> None:
        self.lines += ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{STAMP}", f"RECURRENCE-ID:{was:%Y%m%dT%H%M%S}",
                       f"DTSTART:{stamp(day, start)}", f"DTEND:{stamp(day, end)}", "END:VEVENT"]

    def cancelled(self, uid: str, was: datetime, length: timedelta) -> None:
        self.lines += ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{STAMP}", f"RECURRENCE-ID:{was:%Y%m%dT%H%M%S}",
                       f"DTSTART:{was:%Y%m%dT%H%M%S}", f"DTEND:{was + length:%Y%m%dT%H%M%S}",
                       "STATUS:CANCELLED", "END:VEVENT"]

    def text(self) -> str:
        return "\r\n".join(self.lines + ["END:VCALENDAR"]) + "\r\n"


def build(year: int = 2027) -> str:
    """The sample calendar for 1 Dec (year - 1) .. 31 Dec (year), as .ics text."""
    first, last = date(year - 1, 12, 1), date(year, 12, 31)
    monday = first + timedelta(days=-first.weekday() % 7)          # the first Monday in it
    off = holidays(year)
    conference = span(date(year, 5, 4), date(year, 5, 7))
    vacation = span(nth_weekday(year, 7, 0, 3), nth_weekday(year, 7, 0, 3) + timedelta(days=11))
    work_off = list(off) + conference + vacation
    winter = span(date(year - 1, 12, 21), date(year, 1, 1)) + span(date(year, 12, 20), date(year, 12, 31))
    spring = span(nth_weekday(year, 3, 0, 4), nth_weekday(year, 3, 0, 4) + timedelta(days=4))
    thanksgiving = nth_weekday(year, 11, 3, 4)
    school_off = list(off) + winter + spring + conference + span(thanksgiving - timedelta(days=1), thanksgiving)
    cal = Calendar()

    # Work, on weekdays, off on holidays, the conference and the vacation
    cal.event("Team stand-up", monday, time(9, 15), time(9, 30), days="MO,TU,WE,TH,FR", until=last, skip=work_off)
    cal.event("Weekly planning", monday, time(9, 30), time(10, 0), days="MO", until=last, skip=work_off)
    one_on_one = cal.event("1:1 with manager", monday + timedelta(days=4), time(8, 45), time(9, 15),
                           days="FR", until=last, skip=work_off)
    cal.event("Design review", monday + timedelta(days=2), time(10, 0), time(11, 0),
              rule="FREQ=WEEKLY;INTERVAL=2", days="WE", until=last, skip=work_off)
    cal.event("Project sync", monday + timedelta(days=2), time(14, 0), time(15, 0), days="WE", until=last,
              skip=work_off)
    cal.event("All-hands", nth_weekday(year - 1, 12, 1, 1), time(8, 0), time(9, 0), rule="FREQ=MONTHLY",
              days="1TU", until=last, skip=work_off)
    cal.event("Quarterly planning", nth_weekday(year, 1, 2, 2), time(8, 30), time(12, 0),
              rule="FREQ=MONTHLY;INTERVAL=3", days="2WE", until=last, skip=work_off)

    # The 1:1 moves to Thursday late morning in March, and is cancelled once in April
    moved_from = nth_weekday(year, 3, 4, 2)
    cal.moved(one_on_one, datetime.combine(moved_from, time(8, 45)), moved_from - timedelta(days=1),
              time(11, 0), time(11, 30))
    cal.cancelled(one_on_one, datetime.combine(nth_weekday(year, 4, 4, 1), time(8, 45)), timedelta(minutes=30))

    # Family: school drop-off twice a week in term time, Saturday soccer in spring and autumn
    cal.event("School drop-off", monday + timedelta(days=1), time(8, 0), time(8, 30), days="TU,TH",
              until=date(year, 6, 11), skip=school_off)
    cal.event("School drop-off", nth_weekday(year, 8, 1, 4), time(8, 0), time(8, 30), days="TU,TH",
              until=last, skip=school_off)
    cal.event("Kids' soccer", nth_weekday(year, 3, 5, 1), time(9, 0), time(10, 30), days="SA",
              until=nth_weekday(year, 5, 5, 3))
    cal.event("Kids' soccer", nth_weekday(year, 9, 5, 2), time(9, 0), time(10, 30), days="SA",
              until=nth_weekday(year, 11, 5, 3))
    cal.event("Farmers market", nth_weekday(year, 5, 6, 1), time(8, 0), time(9, 30), days="SU",
              until=nth_weekday(year, 10, 6, -1), extra=["TRANSP:TRANSPARENT"])

    # One-off mornings
    cal.event("Team breakfast", nth_weekday(year - 1, 12, 2, 3), time(7, 45), time(9, 0))
    cal.event("Early flight for a weekend away", nth_weekday(year - 1, 12, 5, 3), time(6, 40), time(10, 5))
    cal.event("Dentist", nth_weekday(year, 2, 2, 3), time(8, 0), time(9, 0))
    cal.event("Car service drop-off", nth_weekday(year, 3, 1, 4), time(7, 0), time(7, 45))
    cal.event("Flight to the conference", conference[0], time(6, 10), time(9, 35))
    cal.event("Annual physical", nth_weekday(year, 6, 1, 2), time(7, 45), time(8, 45))
    cal.event("Parent-teacher conference", nth_weekday(year, 10, 3, 2), time(8, 0), time(8, 30))
    cal.event("Flight to see family", date(year, 12, 18), time(7, 15), time(11, 50))

    # All day: an import skips these
    for day, name in sorted(off.items()):
        cal.event(name, day, None)
    cal.event("Conference", conference[1], None, conference[-1])
    cal.event("Vacation", vacation[0], None, vacation[-1])
    return cal.text()


def main(argv: list[str]) -> None:
    year = int(argv[0]) if argv else 2027
    OUT.write_bytes(build(year).encode())
    print(f"Wrote {OUT.relative_to(ROOT)}: 1 Dec {year - 1} to 31 Dec {year}")


if __name__ == "__main__":
    main(sys.argv[1:])
