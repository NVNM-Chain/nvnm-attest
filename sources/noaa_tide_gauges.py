"""US tide gauge water levels, every 6 minutes at about 290 NOAA stations, one record per station per hour.
Public domain, no key.

NOAA's Center for Operational Oceanographic Products and Services (CO-OPS) runs the US network of tide gauges on
the coasts, in harbours, on islands from Alaska to Puerto Rico and on the Great Lakes, and publishes a water level
every 6 minutes. A record holds one station's readings for one UTC hour (usually 10): the station id, name,
latitude and longitude, the datum the levels are measured against (MLLW, mean lower low water, for tidal stations;
IGLD, the International Great Lakes Datum, on the Great Lakes; STND, the station's own datum, for the few
stations that have neither), the hour, and each reading as NOAA published it: time (t, UTC), level in metres (v),
standard deviation (s), data flags (f) and quality (q, "p" = preliminary). key = station + hour.

Feed: https://api.tidesandcurrents.noaa.gov/api/prod/datagetter?product=water_level&station=<id>&datum=<datum>
&units=metric&time_zone=gmt&format=json&begin_date=<yyyyMMdd HH:mm>&end_date=<yyyyMMdd HH:mm>
(one request per station per run), with the station list from
https://api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/stations.json?type=waterlevels (fetched once a day).
Docs: https://api.tidesandcurrents.noaa.gov/api/prod/

Licence: US government data, public domain ("The information on government servers are in the public domain,
unless specifically annotated otherwise, and may be used freely by the public",
https://tidesandcurrents.noaa.gov/disclaimers.html). NOAA asks for attribution: Source: NOAA CO-OPS. Readings are
preliminary when published and are checked and may be corrected later. Don't suggest that NOAA endorses your bot.
Registry description, for example: "US tide gauge water levels, every 6 minutes at about 290 stations, one record
per station per hour, from NOAA CO-OPS public data. Source: NOAA CO-OPS. Not affiliated with NOAA."

Runs hourly: each run reads the last 6 complete hours (an hour counts as complete an hour after it ends, so late
readings are in) and SKIP_ANCHORED skips any record already in the registry, even after a restart. SKIP_ANCHORED
compares the record's hash, not its key: if a reading arrives late or NOAA corrects one while the hour is still in
the window, the changed record is anchored again as a new version under the same key. About 290 transactions an
hour, plus any such revisions. A station that fails or has no data is skipped and the others still return.

Verify a record: request the feed for its station and datum with begin_date and end_date set to the hour
(<yyyyMMdd HH>:00 to <yyyyMMdd HH>:54), pass the response to build() with the datum and hour, and run
scripts/verify.py --json. NOAA's later quality control can change a preliminary reading; after that, use the
copy the bot keeps in data/<registry>/.
"""
import http.client
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

NAME = "noaa-tide-gauges"
DESCRIPTION = ("US tide gauge water levels, every 6 minutes at about 290 stations, one record per station per hour, "
               "from NOAA CO-OPS public data. Source: NOAA CO-OPS. Not affiliated with NOAA.")
DEFAULT_EVERY = 3600        # seconds; each run finds one new complete hour per station
BATCH = 1                   # one transaction per station hour, about 290 an hour plus revisions
PUBLIC = False              # hash only: ten readings make metadata too large to keep on chain
SKIP_ANCHORED = True        # each run reads the last 6 hours: anchor each version of a station hour once

API = "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter"
STATIONS = "https://api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/stations.json?type=waterlevels"
HOURS = 6                   # complete hours read each run
LAG = timedelta(hours=1)    # an hour counts as complete this long after it ends
PAUSE = 0.1                 # seconds between requests
_stations = {"list": [], "at": 0.0}


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "nvnm-attest"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def _station_list():
    """(id, datum) for every water level station, fetched once a day; the last good list is kept if that fails."""
    if not _stations["list"] or time.time() - _stations["at"] > 86400:
        try:
            found = []
            for s in _get(STATIONS).get("stations") or []:
                datum = "IGLD" if s.get("greatlakes") else "MLLW" if s.get("tidal") else "STND"
                found.append((str(s["id"]), datum))
            if found:
                _stations["list"], _stations["at"] = sorted(found), time.time()
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as e:
            if not _stations["list"]:
                raise
            print(f"  tide gauges: station list not refreshed ({e})", file=sys.stderr)
    return _stations["list"]


def build(response, datum, hour):
    """One record: response is the feed's JSON for one station, datum as requested, hour is 'YYYY-MM-DDTHH'.
    None if the station has no readings in that hour."""
    meta = response["metadata"]
    rows = [{k: row[k] for k in ("t", "v", "s", "f", "q")}
            for row in response.get("data") or [] if row["t"].replace(" ", "T").startswith(hour)]
    if not rows:
        return None
    return {
        "station": meta["id"],
        "name": meta["name"],
        "lat": meta["lat"],
        "lon": meta["lon"],
        "datum": datum,
        "hour": hour,
        "readings": sorted(rows, key=lambda r: r["t"]),
    }


def fetch():
    last = (datetime.now(timezone.utc) - LAG).replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
    hours = [(last - timedelta(hours=back)).strftime("%Y-%m-%dT%H") for back in range(HOURS)]
    first = last - timedelta(hours=HOURS - 1)
    span = {"begin_date": first.strftime("%Y%m%d %H:%M"),
            "end_date": (last + timedelta(minutes=54)).strftime("%Y%m%d %H:%M")}
    records, failed = {}, []
    for station, datum in _station_list():
        time.sleep(PAUSE)
        query = {"product": "water_level", "station": station, "datum": datum, "units": "metric",
                 "time_zone": "gmt", "format": "json", "application": "nvnm-attest", **span}
        try:
            response = _get(f"{API}?{urllib.parse.urlencode(query)}")
        except (OSError, ValueError, http.client.HTTPException) as e:
            failed.append(f"{station} ({e})")
            continue
        if "error" in response:
            continue  # no data for this station in the window (out of service)
        for hour in hours:
            try:
                record = build(response, datum, hour)
            except (KeyError, TypeError, AttributeError):
                failed.append(f"{station} (unexpected response)")
                break
            if record:
                stamp = hour.replace("-", "").replace("T", "")
                records[f"coops:{station}:{stamp}"] = record
    if failed:
        print(f"  tide gauges: skipped {len(failed)}: " + "; ".join(failed[:5]), file=sys.stderr)
    return [{"key": k, "uri": f"urn:{k}", "data": records[k]} for k in sorted(records)]
