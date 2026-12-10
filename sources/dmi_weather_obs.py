"""Denmark's hourly weather observations from DMI, one record per station per hour. CC BY 4.0, no key.

DMI, the Danish Meteorological Institute, publishes what its weather stations in Denmark, Greenland and the Faroe
Islands measure through its open metObs API. A record holds one station's values at one full hour: the station
(DMI station id, name, latitude, longitude) and, for each parameter it reported at that hour, the value: air
temperature (temp_dry, degC), relative humidity (humidity, %), wind speed (wind_speed, m/s), wind direction
(wind_dir, deg), highest gust (wind_max, m/s), precipitation over the past hour (precip_past1h, mm) and sea-level
pressure (pressure_at_sea, hPa). key = station id + hour, so each station-hour is anchored once. Around 100
stations report each hour.

Feed: https://opendataapi.dmi.dk/v2/metObs/collections/observation/items (one request per parameter, the last
three full hours); station names from https://opendataapi.dmi.dk/v2/metObs/collections/station/items

Licence: CC BY 4.0, commercial use included (https://www.dmi.dk/friedata/dokumentation/terms-of-use). Source:
DMI. Don't suggest that DMI runs or endorses your bot. Registry description, for example: "Denmark's hourly
weather observations, one record per station per hour, from DMI open data (CC BY 4.0). Source: DMI. Not
affiliated with DMI."

Runs often, anchors once: each run reads the last three hours and SKIP_ANCHORED skips any station-hour already in
the registry, even after a restart. If a value arrives late or DMI corrects it, the station-hour is anchored again
with the new data (same key, new hash), so the chain keeps each version.

Verify a record: query the observation feed with datetime set to that hour for each parameter, build the record
as fetch() does and run scripts/verify.py --json. If DMI has since corrected a value, use the copy the bot keeps in
data/<registry>/.
"""
import json
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

NAME = "dmi-weather-obs"
DESCRIPTION = ("Denmark's hourly weather observations, one record per station per hour, from DMI open data "
               "(CC BY 4.0). Source: DMI. Not affiliated with DMI.")
DEFAULT_EVERY = 900         # seconds; DMI publishes 10-minute and hourly values, the source keeps one per full hour
BATCH = 1                   # one transaction per station-hour, about 100 an hour
PUBLIC = False              # hash only: keeps metadata small (the data is CC BY 4.0, so True is allowed)
SKIP_ANCHORED = True        # each run reads the last three hours: anchor each version once

PARAMETERS = ("temp_dry", "humidity", "wind_speed", "wind_dir", "wind_max", "precip_past1h", "pressure_at_sea")
API = "https://opendataapi.dmi.dk/v2/metObs/collections"
HOURS = 3


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "nvnm-attest", "Accept": "application/geo+json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def _stations():
    """Current name and position of every DMI station, by station id."""
    data = _get(f"{API}/station/items?" + urllib.parse.urlencode({"status": "Active", "limit": 10000}))
    stations = {}
    for f in data.get("features", []):
        p = f.get("properties", {})
        if p.get("validTo") is not None:
            continue  # an older version of the station's metadata
        lon, lat = (f.get("geometry") or {}).get("coordinates", [None, None])[:2]
        stations[p.get("stationId")] = {"id": p.get("stationId"), "name": p.get("name"), "lat": lat, "lon": lon}
    return stations


def build(stations, observations):
    """Group {parameter: [observation features]} into {key: record}. Used by fetch() and to rebuild a record."""
    records = {}
    for param, features in observations.items():
        for f in features:
            p = f.get("properties", {})
            when, sid = p.get("observed", ""), p.get("stationId")
            if when[14:19] != "00:00" or sid not in stations:
                continue  # keep full hours only, from stations with known metadata
            key = f"dmi:{sid}:{when}"
            rec = records.setdefault(key, {"station": stations[sid], "time": when, "obs": {}})
            rec["obs"][param] = p.get("value")
    return records


def fetch():
    stations = _stations()
    end = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(hours=HOURS - 1)
    span = f"{start.strftime('%Y-%m-%dT%H:%M:%SZ')}/{end.strftime('%Y-%m-%dT%H:%M:%SZ')}"
    observations = {}
    for param in PARAMETERS:
        query = urllib.parse.urlencode({"datetime": span, "parameterId": param, "limit": 100000})
        observations[param] = _get(f"{API}/observation/items?{query}").get("features", [])
    records = build(stations, observations)
    return [{"key": k, "uri": f"urn:{k}", "data": records[k]} for k in sorted(records)]
