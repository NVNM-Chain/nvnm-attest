"""Ireland's river and lake water levels from the OPW hydrometric network, one record per gauge reading. CC BY 4.0, no key.

The Office of Public Works runs about 470 water level gauges on Irish rivers, lakes and estuaries and publishes
their latest readings on waterlevel.ie, the same data used to watch for floods. A record holds one gauge's water
level reading: the gauge (OPW station number, name, latitude, longitude), the time of the reading (UTC) and the
water level in metres above the gauge's local datum (sensor 0001). key = station + reading time, so each reading
is anchored once. Most gauges report every 15 minutes.

Feed: https://waterlevel.ie/geojson/latest/ (the latest reading of every sensor at every station; this source
keeps the water level sensor only). Readings older than a day are skipped: those gauges are offline.

Licence: CC BY 4.0 (https://waterlevel.ie/page/api/). Attribution: Contains Irish Public Sector Information
licensed under a Creative Commons Attribution 4.0 International (CC BY 4.0) licence (source waterlevel.ie,
provided by the Office of Public Works). OPW gives no warranty and may reprocess the data. Don't suggest that
OPW runs or endorses your bot. Registry description, for example: "Ireland's river and lake water levels, one
record per gauge reading, from the OPW hydrometric network on waterlevel.ie (CC BY 4.0). Source: Office of
Public Works. Not affiliated with OPW."

Runs every 15 minutes, anchors once: each run sees each gauge's latest reading and SKIP_ANCHORED skips any reading
already in the registry, even after a restart. If OPW reprocesses a reading, it is anchored again with the new
data (same key, new hash), so the chain keeps each version.

Verify a record: take the gauge's CSV for that time, https://waterlevel.ie/data/<day|week|month>/<5-digit
station>_0001.csv (columns datetime, value; a "month" is 35 days), build the record with build() from the
station's name and position in https://waterlevel.ie/geojson/ and the value at that time, and run
scripts/verify.py --json. If OPW has since reprocessed the value, use the copy the bot keeps in data/<registry>/.
"""
import json
import math
import urllib.request
from datetime import datetime, timedelta, timezone

NAME = "opw-river-levels"
DESCRIPTION = ("Ireland's river and lake water levels, one record per gauge reading, from the OPW hydrometric "
               "network on waterlevel.ie (CC BY 4.0). Source: Office of Public Works. Not affiliated with OPW.")
DEFAULT_EVERY = 900         # seconds; most gauges report every 15 minutes
BATCH = 1                   # one transaction per reading, about 450 a run
PUBLIC = False              # hash only: keeps metadata small (the data is CC BY 4.0, so True is allowed)
SKIP_ANCHORED = True        # a gauge that hasn't reported since the last run returns the same reading

FEED = "https://waterlevel.ie/geojson/latest/"
SENSOR = "0001"             # water level; the feed also has temperature, battery voltage and others
MAX_AGE = timedelta(days=1)


def build(station_ref, name, lat, lon, when, value):
    """One record. station_ref is the 10-digit reference from the feed, when is 'YYYY-MM-DDTHH:MM:SSZ'."""
    return {
        "station": {"ref": station_ref, "name": name, "lat": lat, "lon": lon},
        "time": when,
        "level_m": float(value),
    }


def fetch():
    req = urllib.request.Request(FEED, headers={"User-Agent": "nvnm-attest"})
    with urllib.request.urlopen(req, timeout=20) as r:
        features = json.loads(r.read().decode("utf-8")).get("features", [])
    cutoff = (datetime.now(timezone.utc) - MAX_AGE).strftime("%Y-%m-%dT%H:%M:%SZ")
    items = {}
    for f in features:
        p = f.get("properties") or {}
        ref, when, value = p.get("station_ref"), p.get("datetime"), p.get("value")
        if p.get("sensor_ref") != SENSOR or not ref or not when or value in (None, ""):
            continue
        if when < cutoff:
            continue  # gauge offline
        lon, lat = ((f.get("geometry") or {}).get("coordinates") or [None, None])[:2]
        try:
            record = build(ref, p.get("station_name"), lat, lon, when, value)
        except (TypeError, ValueError):
            continue  # a value that isn't a number
        if not math.isfinite(record["level_m"]):
            continue
        items[f"opw:{ref}:{when}"] = record
    return [{"key": k, "uri": f"urn:{k}", "data": items[k]} for k in sorted(items)]
