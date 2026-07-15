"""Generate dummy data for Trail-Scout: an approved-trails CSV and a fake calendar.

Run from the repo root:

    python scripts/generate_data.py
"""

from __future__ import annotations

import csv
import json
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

TRAILS = [
    # (name, length_km, strenuous_level, surrounding_type)
    ("Riverside Loop", 4.2, "Easy", "Open riverside"),
    ("Old Mill Path", 5.0, "Easy", "Shaded forest"),
    ("Cedar Hollow Trail", 6.5, "Moderate", "Shaded forest"),
    ("Sunrise Ridge", 7.8, "Strenuous", "Exposed ridge"),
    ("Meadowbrook Circuit", 3.5, "Easy", "Open meadow"),
    ("Fern Canyon Track", 5.6, "Moderate", "Shaded canyon"),
    ("Lakeview Promenade", 4.8, "Easy", "Open lakeside"),
    ("Granite Steps", 6.0, "Strenuous", "Exposed rock"),
    ("Whispering Pines Loop", 8.2, "Moderate", "Shaded forest"),
    ("Quarry Rim Trail", 9.5, "Strenuous", "Exposed ridge"),
    ("Willow Creek Way", 3.0, "Easy", "Shaded creekside"),
    ("Highland Traverse", 10.4, "Strenuous", "Mixed open/shaded"),
    ("Birchwood Bend", 4.5, "Easy", "Shaded forest"),
    ("Salt Marsh Boardwalk", 3.8, "Easy", "Open wetland"),
    ("Eagle Point Ascent", 8.9, "Strenuous", "Exposed ridge"),
    ("Mossy Glen Loop", 5.2, "Moderate", "Shaded glen"),
    ("Prairie Wind Path", 6.8, "Moderate", "Open grassland"),
    ("Hidden Falls Trail", 7.1, "Moderate", "Shaded canyon"),
    ("Copper Mine Climb", 9.0, "Strenuous", "Exposed rock"),
    ("Aspen Grove Amble", 3.2, "Easy", "Shaded forest"),
    ("Harbor Bluff Walk", 5.4, "Easy", "Open coastal"),
    ("Thornbury Commons", 4.0, "Easy", "Open parkland"),
    ("Redwood Cathedral", 6.2, "Moderate", "Shaded forest"),
    ("Summit Scramble", 11.3, "Strenuous", "Exposed ridge"),
    ("Otter Creek Crossing", 5.8, "Moderate", "Shaded creekside"),
    ("Wildflower Way", 4.6, "Easy", "Open meadow"),
    ("Basalt Column Trail", 7.4, "Strenuous", "Exposed rock"),
    ("Twin Bridges Loop", 6.4, "Moderate", "Mixed open/shaded"),
    ("Foggy Hollow Run", 5.5, "Moderate", "Shaded hollow"),
    ("Kestrel Heights", 8.6, "Strenuous", "Exposed ridge"),
    ("Sycamore Slough", 3.6, "Easy", "Shaded riverside"),
    ("Windmill Plains", 7.0, "Moderate", "Open farmland"),
]

CSV_HEADERS = ["Hike Name", "Length (km)", "Strenuous Level", "Surrounding Type"]


def write_trails_csv() -> Path:
    path = DATA / "trails.csv"
    with path.open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(CSV_HEADERS)
        writer.writerows(TRAILS)
    return path


def write_calendar_json() -> Path:
    """A dummy work calendar: two weeks of events starting today.

    Weekdays get a morning stand-up plus assorted meetings; weekends stay
    light so the agent has more room to suggest longer trails.
    """
    events = []
    start = date.today()
    for offset in range(14):
        day = start + timedelta(days=offset)
        iso = day.isoformat()
        if day.weekday() < 5:  # Mon-Fri
            first_meeting = "09:00" if day.weekday() in (0, 2) else "09:45"
            events.append(
                {"date": iso, "start": first_meeting, "end": "09:30" if first_meeting == "09:00" else "10:15",
                 "title": "Team stand-up"}
            )
            events.append({"date": iso, "start": "11:00", "end": "12:00", "title": "Project sync"})
            if day.weekday() == 4:
                events.append({"date": iso, "start": "08:30", "end": "09:00", "title": "1:1 with manager"})
        else:
            events.append({"date": iso, "start": "11:30", "end": "12:30", "title": "Brunch with friends"})

    path = DATA / "calendar.json"
    path.write_text(json.dumps({"events": events}, indent=2) + "\n")
    return path


if __name__ == "__main__":
    DATA.mkdir(exist_ok=True)
    print(f"Wrote {write_trails_csv().relative_to(ROOT)} ({len(TRAILS)} trails)")
    print(f"Wrote {write_calendar_json().relative_to(ROOT)}")
