"""The solar wind reaching Earth, one record per minute, from NOAA's real-time solar wind feeds. Public domain, no key.

Spacecraft at the L1 point, 1.5 million km sunward of Earth, measure the solar wind about an hour before it reaches
us. NOAA's Space Weather Prediction Center (SWPC) publishes their readings every minute: the plasma (proton speed,
density and temperature) and the interplanetary magnetic field (total field Bt and its components, Bz included; a
strong southward Bz drives geomagnetic storms and aurora). Several spacecraft report (SOLAR1, ACE and IMAP); each row
says which one and whether it is the one SWPC uses ("active"). A record holds one minute: all plasma rows and all
magnetic field rows for that minute, sorted by spacecraft, time and content, exactly as SWPC published them.
key = minute.

Feeds: https://services.swpc.noaa.gov/json/rtsw/rtsw_wind_1m.json and
https://services.swpc.noaa.gov/json/rtsw/rtsw_mag_1m.json (the last 24 hours, one row per spacecraft per minute).

Licence: US government data, public domain (https://www.weather.gov/disclaimer). Source: NOAA SWPC. Don't suggest
that NOAA runs or endorses your bot. Registry description, for example: "Solar wind plasma and magnetic field per
minute at L1, from NOAA SWPC real-time public data. Source: NOAA SWPC. Not affiliated with NOAA."

Runs every 10 minutes: each run reads the minutes from 20 to 80 minutes ago (some spacecraft report several minutes
late) and SKIP_ANCHORED skips any record already in the registry, even after a restart. SKIP_ANCHORED compares
hashes, not keys: if a row for a minute arrives or changes while the minute is still in the window, the changed
minute has a new checksum and is anchored as a separate record carrying the same key in its metadata; the earlier
record stays as it was. About 1,440 records a day.

Verify a record: for 24 hours, take that minute's rows from both feeds, pass them to build(), and run
scripts/verify.py --json. After that, use the copy the bot keeps in data/<registry>/.
"""
import json
import urllib.request
from datetime import datetime, timedelta, timezone

NAME = "noaa-solar-wind"
DESCRIPTION = ("Solar wind plasma and magnetic field per minute at L1, from NOAA SWPC real-time public data. Source: "
               "NOAA SWPC. Not affiliated with NOAA.")
DEFAULT_EVERY = 600         # seconds; each run finds about 10 new minutes
BATCH = 1                   # one transaction per minute of data
PUBLIC = False              # hash only: a minute's rows are too large for on-chain metadata
SKIP_ANCHORED = True        # each run reads an hour of minutes: anchor each distinct minute once

WIND = "https://services.swpc.noaa.gov/json/rtsw/rtsw_wind_1m.json"
MAG = "https://services.swpc.noaa.gov/json/rtsw/rtsw_mag_1m.json"
FIRST, LAST = 20, 80        # minutes ago: the window read each run


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "nvnm-attest"})
    with urllib.request.urlopen(req, timeout=20) as r:
        rows = json.loads(r.read().decode("utf-8"))
    if not isinstance(rows, list):
        raise ValueError(f"unexpected response from {url}")
    return rows


def _minute(row):
    """The minute a row falls in ("2026-12-24T00:44:00", or "...:33:10" for some rows), or None if malformed."""
    if not isinstance(row, dict) or not isinstance(row.get("time_tag"), str) or not isinstance(row.get("source"), str):
        return None
    return row["time_tag"][:16]


def build(minute, wind_rows, mag_rows):
    """One record: minute is 'YYYY-MM-DDTHH:MM' (UTC); the rows are that minute's rows from each feed."""
    def pick(rows):
        # a spacecraft can publish two rows for one minute (one of them empty), so the whole row breaks ties:
        # without it their order follows the feed, which changes, and the same data would hash differently
        return sorted((r for r in rows if _minute(r) == minute),
                      key=lambda r: (r["source"], r["time_tag"], json.dumps(r, sort_keys=True)))
    return {"minute": minute, "wind": pick(wind_rows), "mag": pick(mag_rows)}


def fetch():
    wind, mag = _get(WIND), _get(MAG)
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0, tzinfo=None)
    minutes = [(now - timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M") for m in range(FIRST, LAST + 1)]
    items = []
    for minute in minutes:
        record = build(minute, wind, mag)
        if not record["wind"] and not record["mag"]:
            continue  # nothing published for that minute (a data gap)
        stamp = minute.replace("-", "").replace("T", "").replace(":", "")[2:]
        items.append({"key": f"sw:{stamp}", "uri": f"urn:swpc:sw:{stamp}", "data": record})
    return sorted(items, key=lambda it: it["key"])
