"""Austria's weather observations from GeoSphere Austria, one record per station per hour. CC BY 4.0, no key.

GeoSphere Austria, the national weather and geology service, runs about 280 automatic weather stations (TAWES)
across Austria, from the Vienna basin to the high Alps, and publishes their 10-minute values through its open
data hub. A record holds one station's values at one full hour: the station (id, name, state, latitude,
longitude, altitude), the time, and for air temperature (TL), relative humidity (RF), wind speed (FF), wind
direction (DD), gust (FFX), precipitation over the last 10 minutes (RR) and air pressure (P) the value, unit and
GeoSphere's parameter name. A value with no reading is null. key = station id + hour, so each station-hour is
anchored once.

Feed: https://dataset.api.hub.geosphere.at/v1/station/historical/tawes-v1-10min, the last three full hours
Station list: https://dataset.api.hub.geosphere.at/v1/station/current/tawes-v1-10min/metadata
Docs: https://dataset.api.hub.geosphere.at/v1/docs/

Licence: CC BY 4.0 (https://data.hub.geosphere.at/dataset/tawes-v1-10min). Source: GeoSphere Austria. Don't
suggest that GeoSphere Austria runs or endorses your bot. Registry description, for example: "Austria's hourly
weather observations, one record per station per hour, from the GeoSphere Austria data hub (CC BY 4.0). Source:
GeoSphere Austria. Not affiliated with GeoSphere Austria."

Runs often, anchors once: each run reads the last three hours and SKIP_ANCHORED skips any station-hour already in
the registry, even after a restart. If a value arrives late or is corrected, the station-hour is anchored again
with the new data (same key, new hash), so the chain keeps each version.

Verify a record: query the feed above with start and end set to that hour and station_ids set to the station,
build the record as fetch() does and run scripts/verify.py --json. Station names come from the station list. If
GeoSphere has since corrected a value, use the copy the bot keeps in data/<registry>/.
"""
import json
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

NAME = "geosphere-weather-obs"
DESCRIPTION = ("Austria's hourly weather observations, one record per station per hour, from the GeoSphere Austria "
               "data hub (CC BY 4.0). Source: GeoSphere Austria. Not affiliated with GeoSphere Austria.")
DEFAULT_EVERY = 900         # seconds; values arrive every 10 minutes, the source keeps one per full hour
BATCH = 1                   # one transaction per station-hour, about 280 an hour
PUBLIC = False              # hash only: metadata over about 500 bytes fails gas estimation in this kit version
SKIP_ANCHORED = True        # each run reads the last three hours: anchor each version once

PARAMETERS = ("TL", "RF", "FF", "DD", "FFX", "RR", "P")
API = "https://dataset.api.hub.geosphere.at/v1/station"
HOURS = 3


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "nvnm-attest", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def _stations():
    meta = _get(f"{API}/current/tawes-v1-10min/metadata")
    return {s["id"]: {k: s.get(k) for k in ("id", "name", "state", "lat", "lon", "altitude")}
            for s in meta.get("stations", []) if s.get("is_active")}


def build(stations, data):
    """Turn one historical-feed response into {key: record}. Used by fetch() and to rebuild a record."""
    times = data.get("timestamps", [])
    records = {}
    for feature in data.get("features", []):
        props = feature.get("properties", {})
        station = stations.get(str(props.get("station")))
        if station is None:
            continue
        params = props.get("parameters", {})
        for i, ts in enumerate(times):
            obs = {}
            for p in PARAMETERS:
                values = params.get(p, {}).get("data") or []
                obs[p] = {"value": values[i] if i < len(values) else None,
                          "unit": params.get(p, {}).get("unit"), "name": params.get(p, {}).get("name")}
            if all(o["value"] is None for o in obs.values()):
                continue  # no reading at all for this hour
            key = f"geosphere:{station['id']}:{ts}"
            records[key] = {"station": station, "time": ts, "obs": obs}
    return records


def fetch():
    stations = _stations()
    end = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(hours=HOURS - 1)
    query = urllib.parse.urlencode({
        "parameters": ",".join(PARAMETERS), "station_ids": ",".join(sorted(stations)),
        "start": start.strftime("%Y-%m-%dT%H:%M"), "end": end.strftime("%Y-%m-%dT%H:%M")})
    # the historical feed returns every 10-minute step between start and end; keep the full hours only
    data = _get(f"{API}/historical/tawes-v1-10min?{query}")
    keep = [i for i, ts in enumerate(data.get("timestamps", [])) if ts[14:16] == "00"]
    data["timestamps"] = [data["timestamps"][i] for i in keep]
    for feature in data.get("features", []):
        for p in feature.get("properties", {}).get("parameters", {}).values():
            p["data"] = [p["data"][i] for i in keep if i < len(p.get("data") or [])]
    records = build(stations, data)
    return [{"key": k, "uri": f"urn:{k}", "data": records[k]} for k in sorted(records)]
