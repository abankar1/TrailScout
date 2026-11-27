"""Generate Trail-Scout's demo data: the trails CSV and the weekday calendar template.

The calendar is a weekly template, so it never runs out. Put one-off changes
under "dated" in data/schedule.json, keyed by YYYY-MM-DD; a dated entry
replaces that day's weekday events (an empty list means a free morning).

The run log (data/run_log.csv) is personal and is not generated here; demo
mode builds a synthetic history on the fly instead.

Usage:
    python scripts/generate_data.py            # rewrite data/trails.csv and data/schedule.json
"""

from __future__ import annotations

import csv
import json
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

STANDUP_EARLY = {"start": "09:00", "end": "09:30", "title": "Team stand-up"}
STANDUP_LATE = {"start": "09:45", "end": "10:15", "title": "Team stand-up"}
PROJECT_SYNC = {"start": "11:00", "end": "12:00", "title": "Project sync"}
ONE_ON_ONE = {"start": "08:30", "end": "09:00", "title": "1:1 with manager"}
BRUNCH = {"start": "11:30", "end": "12:30", "title": "Brunch with friends"}

SCHEDULE = {
    "weekly": {
        "Mon": [STANDUP_EARLY, PROJECT_SYNC],
        "Tue": [STANDUP_LATE, PROJECT_SYNC],
        "Wed": [STANDUP_EARLY, PROJECT_SYNC],
        "Thu": [STANDUP_LATE, PROJECT_SYNC],
        "Fri": [ONE_ON_ONE, STANDUP_LATE, PROJECT_SYNC],
        "Sat": [BRUNCH],
        "Sun": [BRUNCH],
    },
    "dated": {},
}


def write_trails_csv() -> Path:
    path = DATA / "trails.csv"
    with path.open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(CSV_HEADERS)
        writer.writerows(TRAILS)
    return path


def write_schedule_json() -> Path:
    path = DATA / "schedule.json"
    path.write_text(json.dumps(SCHEDULE, indent=2) + "\n")
    return path


if __name__ == "__main__":
    DATA.mkdir(exist_ok=True)
    print(f"Wrote {write_trails_csv().relative_to(ROOT)} ({len(TRAILS)} trails)")
    print(f"Wrote {write_schedule_json().relative_to(ROOT)}")
