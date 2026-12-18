"""Germany's air quality, one record per monitoring station per hour, from the Umweltbundesamt air data API.

The federal states and the Umweltbundesamt (German Environment Agency) run about 400 air monitoring stations, from
busy city streets to rural background sites, and publish hourly results shortly after measuring. A record holds one
station's hour: the station (UBA id, code, name, city, latitude, longitude, state network code, setting such as urban
or rural, type such as traffic or background), the hour's start and end as published (German local time, CET or
CEST), the overall air quality index (0 to 4, higher is worse), whether the hour is incomplete (not all components
measured), and for each component measured that hour its value and index, under UBA's component codes: PM10,
PM2 (PM2.5), NO2, O3 and SO2 in ug/m3, CO in mg/m3, and others where a station measures them. key = station +
hour start.

Feed: https://luftdaten.umweltbundesamt.de/api/air-data/v4/airquality/json?date_from=..&time_from=..&date_to=..
&time_to=..&lang=en (all stations, a window of hours), with station and component names from
.../meta/json?use=measure&lang=en&date_from=..&date_to=.. (fetched once a day). Docs:
https://luftdaten.umweltbundesamt.de/api/air-data/v4/doc

Licence: data may be used, copied, changed and passed on, including commercially, if the Umweltbundesamt is named
as the source and changes are noted (§ 12a EGovG,
https://luftdaten.umweltbundesamt.de/datenschutz-haftung-und-urheberrecht; GovData lists the API under Datenlizenz
Deutschland Namensnennung 2.0). Source: Umweltbundesamt, data changed
(fields selected and restructured). Current-year data are not final; the final data follow the next June. Don't
suggest that the Umweltbundesamt endorses your bot. Registry description, for example: "Germany's air quality,
one record per monitoring station per hour with PM10, PM2.5, NO2 and O3, from the Umweltbundesamt air data API.
Source: Umweltbundesamt, data changed. Not affiliated with the Umweltbundesamt."

Runs hourly, anchors once: each run reads the last eight hours, because hours are often published two to three hours
late and some stations report several hours after the rest, and SKIP_ANCHORED skips any station-hour already in the
registry, even after a restart. If a value arrives late or is corrected, the station-hour is anchored again with the
new data (same key, new hash), so the chain keeps each version.

Verify a record: request the airquality feed for that hour (date_from and date_to = the hour's date, time_from and
time_to = the hour of its end, 1 to 24, German local time), pass the station's entry to build() with the station and
component tables, and run scripts/verify.py --json. If the value has since changed, use the copy the bot keeps in
data/<registry>/.
"""
import http.client
import json
import math
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    BERLIN = ZoneInfo("Europe/Berlin")
except Exception:  # no time zone database: CET, the eight-hour window absorbs the summer hour
    BERLIN = timezone(timedelta(hours=1))

NAME = "germany-air-quality"
DESCRIPTION = ("Germany's air quality, one record per monitoring station per hour with PM10, PM2.5, NO2 and O3, from "
               "the Umweltbundesamt air data API. Source: Umweltbundesamt, data changed. Not affiliated with the "
               "Umweltbundesamt.")
DEFAULT_EVERY = 3600        # seconds; stations publish hourly averages
BATCH = 1                   # one transaction per station-hour, about 400 a run
PUBLIC = False              # hash only
SKIP_ANCHORED = True        # each run reads the last eight hours: anchor each version once

API = "https://luftdaten.umweltbundesamt.de/api/air-data/v4"
HOURS = 8                   # publishing lags two to three hours, and some stations come in later still
_meta = {"stations": {}, "components": {}, "at": 0.0}


def _get(path, params):
    url = f"{API}/{path}?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "nvnm-attest"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def _tables(force=False):
    """Station and component tables, refreshed once a day, or now when force is set."""
    if not force and _meta["stations"] and time.time() - _meta["at"] < 86400:
        return _meta["stations"], _meta["components"]
    today = datetime.now(BERLIN)
    try:
        meta = _get("meta/json", {"use": "measure", "lang": "en",  # stations come back only for days with data
                                  "date_from": (today - timedelta(days=1)).strftime("%Y-%m-%d"),
                                  "date_to": today.strftime("%Y-%m-%d")})
    except (OSError, ValueError, http.client.HTTPException):
        if _meta["stations"]:  # a failed refresh keeps the cached tables; it is tried again next run
            return _meta["stations"], _meta["components"]
        raise
    stations = {}
    for sid, s in (meta.get("stations") or {}).items():
        try:  # fields per the API doc: id, code, name, city, ..., lon 7, lat 8, ..., network 12, setting 14, type 16
            stations[sid] = {"id": s[0], "code": s[1], "name": s[2], "city": s[3], "lat": float(s[8]),
                             "lon": float(s[7]), "network": s[12], "setting": s[14], "type": s[16]}
        except (IndexError, TypeError, ValueError):
            continue
    components = {cid: c[1] for cid, c in (meta.get("components") or {}).items()
                  if isinstance(c, list) and len(c) > 1}
    if stations:  # an empty answer keeps the previous tables, and the refresh is tried again next run
        _meta.update(stations=stations, components=components, at=time.time())
    return _meta["stations"], _meta["components"]


def build(station, start, entry, components):
    """One record from one station's entry for one hour: [end, index, incomplete, [component, value, index, ..]..]."""
    measured = {}
    for c in entry[3:]:
        code = components.get(str(c[0]), str(c[0]))
        value = float(c[1])
        if not math.isfinite(value):
            raise ValueError("value is not a finite number")
        measured[code] = {"value": value, "index": c[2]}
    return {
        "station": station,
        "start": start,
        "end": entry[0],
        "index": entry[1],
        "incomplete": bool(entry[2]),
        "components": dict(sorted(measured.items())),
    }


def fetch():
    stations, components = _tables()
    now = datetime.now(BERLIN).replace(minute=0, second=0, microsecond=0)
    first = now - timedelta(hours=HOURS)
    # time_from / time_to are the hour's end, 1 to 24, in German local time
    params = {"date_from": first.strftime("%Y-%m-%d"), "time_from": first.hour + 1,
              "date_to": now.strftime("%Y-%m-%d"), "time_to": now.hour or 24, "lang": "en"}
    if now.hour == 0:  # the hour ending at midnight belongs to the day before
        params["date_to"] = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    data = _get("airquality/json", params).get("data") or {}
    if any(str(sid) not in stations for sid in data):  # a new or returning station: refresh once
        stations, components = _tables(force=True)
    items = {}
    for sid, hours in data.items():
        station = stations.get(str(sid))
        if station is None or not isinstance(hours, dict):
            continue
        for start, entry in hours.items():
            try:
                record = build(station, start, entry, components)
            except (IndexError, TypeError, ValueError):
                continue  # a malformed entry must not block the others
            items[f"uba-air:{station['code']}:{start.replace(' ', 'T')}"] = record  # no space in the key or urn
    return [{"key": k, "uri": f"urn:{k}", "data": items[k]} for k in sorted(items)]
