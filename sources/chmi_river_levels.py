"""Czech river levels and flows every 10 minutes at about 550 CHMI gauges, one record per gauge per hour. CC BY 4.0,
no key.

The Czech Hydrometeorological Institute (CHMI, in Czech ČHMÚ) runs the national network of river gauges and
publishes their readings as open data. A record holds one gauge's observations for one UTC hour (usually 6 readings
per series): the gauge id, the hour, and each observed series as CHMI publishes it: water level H (cm), discharge Q
(m3/s) and water temperature TH (°C) where the gauge measures them, each with its unit and readings (time, value and
CHMI's "affected" flag). Forecast series (ids ending in _F) are left out. key = gauge + hour.

Feeds: https://opendata.chmi.cz/hydrology/now/data/<gauge>.json (one file per gauge with today's readings, UTC;
the list of gauges is the folder's index) and https://opendata.chmi.cz/hydrology/recent/data/<yyyymmdd>_<gauge>.json
(the same file for each past day, kept for the year). Station details: https://opendata.chmi.cz/hydrology/now/metadata/.

Licence: Creative Commons Attribution 4.0 ("Produkty Českého hydrometeorologického ústavu dostupné na těchto
webových stránkách podléhají licenci Creative Commons 4.0 CC-BY",
https://www.chmi.cz/vylou%C4%8Den%C3%AD-odpov%C4%9Bdnosti).
Source: ČHMÚ (Czech Hydrometeorological Institute). Readings are operational and may be corrected later. Don't
suggest that CHMI endorses your bot. Registry description, for example: "Czech river levels and flows every 10
minutes at about 550 gauges, one record per gauge and hour, from CHMI open data (CC BY 4.0). Source: CHMI. Not
affiliated with the Czech Hydrometeorological Institute."

Runs hourly: each run keeps the 3 hours from 2 to 4 hours ago (the newest hour appears about an hour late), reading
each gauge's file for today and, for hours of the day before (just after midnight UTC), its file for that day.
SKIP_ANCHORED skips any record already in the registry, even after a restart. It compares hashes, not keys: if CHMI
corrects a reading while its hour is still in the window, the changed hour has a new checksum and is anchored as a
separate record carrying the same key in its metadata; the earlier record stays as it was. About 550 records an
hour. A file that fails is skipped and read again by the next run; if every file fails, the run fails, so the bot
retries in 10 minutes instead of an hour.

Verify a record: fetch the gauge's file for the record's day (today's file, or the recent/data file for a past day),
pass it to build() with the gauge and hour, and run scripts/verify.py --json.
"""
import http.client
import json
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

NAME = "chmi-river-levels"
DESCRIPTION = ("Czech river levels and flows every 10 minutes at about 550 gauges, one record per gauge and hour, from "
               "CHMI open data (CC BY 4.0). Source: CHMI. Not affiliated with the Czech Hydrometeorological Institute.")
DEFAULT_EVERY = 3600        # seconds; files are refreshed hourly
BATCH = 1                   # one transaction per gauge and hour, about 550 an hour
PUBLIC = False              # hash only: an hour of several series is too large for on-chain metadata
SKIP_ANCHORED = True        # each run reads 3 hours: anchor each distinct gauge hour once

NOW = "https://opendata.chmi.cz/hydrology/now/data/"
RECENT = "https://opendata.chmi.cz/hydrology/recent/data/"
FIRST, LAST = 2, 4          # hours ago: the window read each run


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "nvnm-attest"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8")


def build(doc, gauge, hour):
    """One record: doc is the gauge's file (parsed JSON), hour 'YYYY-MM-DDTHH' (UTC). None if no reading that hour."""
    series = {}
    for obj in doc.get("objList") or []:
        if obj.get("objID") != gauge:
            continue
        for ts in obj.get("tsList") or []:
            sid = ts.get("tsConID")
            if not isinstance(sid, str) or sid.endswith("_F"):
                continue  # a forecast, not an observation
            rows = [{"dt": r["dt"], "value": r["value"], "affected": r.get("affected")}
                    for r in ts.get("tsData") or [] if isinstance(r.get("dt"), str) and r["dt"].startswith(hour)]
            if rows:
                series[sid] = {"unit": ts.get("unit"), "data": sorted(rows, key=lambda r: r["dt"])}
    if not series:
        return None
    return {"gauge": gauge, "hour": hour, "series": dict(sorted(series.items()))}


def fetch():
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    today = now.strftime("%Y-%m-%d")
    hours = [(now - timedelta(hours=back)).strftime("%Y-%m-%dT%H") for back in range(FIRST, LAST + 1)]
    days = {}  # day -> its hours in the window
    for hour in hours:
        days.setdefault(hour[:10], []).append(hour)
    gauges = sorted(set(re.findall(r'href="([0-9A-Za-z-]+)\.json"', _get(NOW))))
    if not gauges:
        raise RuntimeError("chmi: the data folder lists no gauge files")
    records, failed, tried = {}, [], 0
    for gauge in gauges:
        for day, day_hours in sorted(days.items()):
            url = f"{NOW}{gauge}.json" if day == today else f"{RECENT}{day.replace('-', '')}_{gauge}.json"
            tried += 1
            try:
                doc = json.loads(_get(url))
            except (OSError, ValueError, http.client.HTTPException) as e:
                failed.append(f"{gauge} {day} ({e})")
                continue
            for hour in day_hours:
                try:
                    record = build(doc, gauge, hour)
                except (KeyError, TypeError, AttributeError):
                    failed.append(f"{gauge} {day} (unexpected file)")
                    break
                if record:
                    records[f"chmi:{gauge}:{hour.replace('-', '').replace('T', '')}"] = record
    if len(failed) == tried:
        raise RuntimeError(f"chmi: every file failed, first: {failed[0]}")
    if failed:
        print(f"  chmi: skipped {len(failed)}: " + "; ".join(failed[:5]), file=sys.stderr)
    return [{"key": k, "uri": f"urn:{k}", "data": records[k]} for k in sorted(records)]
