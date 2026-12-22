"""Japan's weather every 10 minutes at about 1,280 AMeDAS stations, from the Japan Meteorological Agency (JMA).
Public Data License 1.0 (compatible with CC BY 4.0), no key.

AMeDAS is JMA's network of automatic weather stations, from Hokkaido to Okinawa. Every 10 minutes JMA publishes what
each station measured: temperature, precipitation (10 minutes, 1, 3 and 24 hours), wind speed and direction,
sunshine, humidity, snow depth and pressure where the station has the sensor. Each value comes as [value, quality
flag], exactly as JMA publishes it. A record holds one region's stations at one 10-minute time: the region (the first
two digits of the station ids, 63 regions with 3 to 47 stations each), the time (Japan time, as JMA gives it) and
each station's observations keyed by station id. key = region + time.

Feed: https://www.jma.go.jp/bosai/amedas/data/map/<yyyymmddHHMM>00.json (every station at one 10-minute time, Japan
time), with the newest time from https://www.jma.go.jp/bosai/amedas/data/latest_time.txt. Station names and
positions: https://www.jma.go.jp/bosai/amedas/const/amedastable.json.

Licence: JMA website terms of use, based on the Public Data License (Version 1.0) and compatible with CC BY 4.0
(https://www.jma.go.jp/jma/en/copyright.html). Credit the source: Source: Japan Meteorological Agency website
(https://www.jma.go.jp/bosai/amedas/). The terms' restrictions concern forecasts and warnings, not observations.
Don't suggest that JMA endorses your bot. Registry description, for example: "Japan's weather every 10 minutes at
about 1,280 AMeDAS stations, one record per region and time. Source: Japan Meteorological Agency website. Not
affiliated with the Japan Meteorological Agency."

Runs every 10 minutes: each run reads the 5 times from 20 to 60 minutes before JMA's newest time (a time is read
once JMA has had 20 minutes to fill in late stations) and SKIP_ANCHORED skips any record already in the registry,
even after a restart. SKIP_ANCHORED compares hashes: if JMA changes a time's data while it is still in the window,
the changed region is anchored again as a new version under the same key. About 63 records a time, 378 an hour. A
time that fails is skipped and read again by the next run while it is in the window.

Verify a record: fetch the feed for its time (JMA keeps the files for at least a week), pass it to build() with the
region and time, and run scripts/verify.py --json. After that, use the copy the bot keeps in data/<registry>/.
"""
import http.client
import json
import sys
import time
import urllib.request
from datetime import datetime, timedelta

NAME = "jma-amedas-weather"
DESCRIPTION = ("Japan's weather every 10 minutes at about 1,280 AMeDAS stations, one record per region and time. "
               "Source: Japan Meteorological Agency website. Not affiliated with the Japan Meteorological Agency.")
DEFAULT_EVERY = 600         # seconds; JMA publishes every 10 minutes
BATCH = 1                   # one transaction per region and time, about 378 an hour
PUBLIC = False              # hash only: a region's observations are too large for on-chain metadata
SKIP_ANCHORED = True        # each run reads 5 times: anchor each version of a region and time once

BASE = "https://www.jma.go.jp/bosai/amedas/data"
FIRST, LAST = 20, 60        # minutes before JMA's newest time: the window read each run
PAUSE = 0.5                 # seconds between requests


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "nvnm-attest"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8")


def build(snapshot, region, stamp):
    """One record: snapshot is the feed's JSON for one time, region two digits, stamp 'yyyymmddHHMM' (Japan time).
    None if no station of that region is in the snapshot."""
    stations = {sid: snapshot[sid] for sid in sorted(snapshot) if sid[:2] == region}
    if not stations:
        return None
    t = datetime.strptime(stamp, "%Y%m%d%H%M")
    return {"region": region, "time": t.strftime("%Y-%m-%dT%H:%M+09:00"), "stations": stations}


def fetch():
    newest = datetime.fromisoformat(_get(f"{BASE}/latest_time.txt").strip()).replace(tzinfo=None)  # Japan time
    stamps = [(newest - timedelta(minutes=m)).strftime("%Y%m%d%H%M") for m in range(FIRST, LAST + 1, 10)]
    records, failed = {}, []
    for stamp in stamps:
        time.sleep(PAUSE)
        try:
            snapshot = json.loads(_get(f"{BASE}/map/{stamp}00.json"))
        except (OSError, ValueError, http.client.HTTPException) as e:
            failed.append(f"{stamp} ({e})")
            continue
        if not isinstance(snapshot, dict):
            failed.append(f"{stamp} (unexpected response)")
            continue
        for region in sorted({sid[:2] for sid in snapshot if isinstance(sid, str) and len(sid) == 5}):
            record = build(snapshot, region, stamp)
            if record:
                records[f"amedas:{region}:{stamp}"] = record
    if failed:
        print("  amedas: skipped " + "; ".join(failed), file=sys.stderr)
    return [{"key": k, "uri": f"urn:{k}", "data": records[k]} for k in sorted(records)]
