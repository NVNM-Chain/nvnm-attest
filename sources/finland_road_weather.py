"""Finland's road weather stations, one record per station per hour: air and road temperature, wind, road condition.

Fintraffic runs about 530 weather stations along Finnish main roads and publishes their readings through its open
Digitraffic API. Road maintenance crews use them to decide when to salt or plough. A record holds one station's
readings at one measurement time: the station (Digitraffic id, name, latitude, longitude), the measurement time
(UTC) and these values, each null if the station doesn't measure it or didn't report it at that time: air
temperature (air_temp, degC), road surface temperature (road_temp, degC), relative humidity (humidity, %), dew
point (dew_point, degC), mean wind (wind, m/s), highest gust (gust, m/s), wind direction (wind_dir, deg),
precipitation intensity (precip, mm/h), visibility (visibility, km), road condition code (road_condition) and
warning code (warning). key = station + measurement time.

Codes: road_condition and warning are Digitraffic sensor codes (sensors 27 KELI_1 and 29 VAROITUS_1). Road
condition: 0 sensor fault, 1 dry, 2 moist, 3 wet, 4 wet and salty, 5 frost, 6 snow, 7 ice, 8 probably moist and
salty, 9 slushy. Warning: 0 OK, 1 beware, 2 alarm, 3 frost, 4 rain. Full and current lists:
https://tie.digitraffic.fi/api/weather/v1/sensors

Feed: https://tie.digitraffic.fi/api/weather/v1/stations/data (latest readings of every station) and
https://tie.digitraffic.fi/api/weather/v1/stations (names and positions). Docs: https://www.digitraffic.fi/en/

Licence: CC BY 4.0, commercial use included (https://www.digitraffic.fi/en/terms-of-service/). Source:
Fintraffic / digitraffic.fi, licence CC 4.0 BY. Records keep a subset of the sensors. Don't suggest that
Fintraffic runs or endorses your bot. Registry description, for example: "Finland's road weather stations, one
record per station per hour with air and road temperature, wind and road condition, from Fintraffic's Digitraffic
open data (CC BY 4.0). Source: Fintraffic / digitraffic.fi. Not affiliated with Fintraffic."

Runs hourly: stations report every few minutes, and this source anchors each station's latest reading once an
hour (about 510 records a run) rather than every reading, to keep the transaction count reasonable. Lower
DEFAULT_EVERY to anchor more often. SKIP_ANCHORED skips a reading already in the registry, for example after a
restart within the hour.

Verify a record: fetch https://tie.digitraffic.fi/api/weather/v1/stations/<station id>/data/history?from=<time
minus 1 s>&to=<time plus 1 s> (from and to must differ; send Accept-Encoding: gzip), pass the values to build()
with the station and time from the record (it keeps the values measured at that time) and run
scripts/verify.py --json. The history endpoint keeps about the last 24 hours; for older records use the copy the
bot keeps in data/<registry>/.
"""
import gzip
import json
import urllib.request

NAME = "finland-road-weather"
DESCRIPTION = ("Finland's road weather stations, one record per station per hour with air and road temperature, "
               "wind and road condition, from Fintraffic's Digitraffic open data (CC BY 4.0). Source: Fintraffic / "
               "digitraffic.fi. Not affiliated with Fintraffic.")
DEFAULT_EVERY = 3600        # seconds; stations report every few minutes, this anchors one reading per station an hour
BATCH = 1                   # one transaction per station reading, about 510 a run
PUBLIC = False              # hash only: keeps metadata small (the data is CC BY 4.0, so True is allowed)
SKIP_ANCHORED = True        # a station that hasn't reported since the last run returns the same reading

API = "https://tie.digitraffic.fi/api/weather/v1"
SENSORS = {                 # Digitraffic sensor id -> field name; the same ids at every station
    1: "air_temp",          # ILMA
    3: "road_temp",         # TIE_1
    21: "humidity",         # ILMAN_KOSTEUS
    9: "dew_point",         # KASTEPISTE
    16: "wind",             # KESKITUULI
    17: "gust",             # MAKSIMITUULI
    18: "wind_dir",         # TUULENSUUNTA
    23: "precip",           # SADE_INTENSITEETTI
    26: "visibility",       # NÄKYVYYS_KM
    27: "road_condition",   # KELI_1
    29: "warning",          # VAROITUS_1
}
ANCHOR = 1                  # the air temperature reading sets a record's measurement time (else the latest kept one)


def _get(path):
    # Digitraffic requires gzip; the Digitraffic-User header identifies the client (no personal data).
    req = urllib.request.Request(f"{API}/{path}", headers={"User-Agent": "nvnm-attest",
                                                            "Digitraffic-User": "nvnm-attest",
                                                            "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=20) as r:
        body = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
    return json.loads(body.decode("utf-8"))


def build(station, when, values):
    """One record. station is {id, name, lat, lon}; values is a list of {id, measuredTime, value} from the API."""
    at = {v.get("id"): v.get("value") for v in values if v.get("measuredTime") == when}
    return {"station": station, "time": when, **{name: at.get(sid) for sid, name in SENSORS.items()}}


def fetch():
    stations = {}
    for f in _get("stations").get("features", []):
        try:
            p = f.get("properties") or {}
            coords = list((f.get("geometry") or {}).get("coordinates") or []) + [None, None]
            stations[p.get("id")] = {"id": p.get("id"), "name": p.get("name"), "lat": coords[1], "lon": coords[0]}
        except (AttributeError, TypeError, ValueError):
            continue  # malformed station metadata must not block the others
    items = {}
    for s in _get("stations/data").get("stations", []):
        try:
            station = stations.get(s.get("id"))
            values = [v for v in s.get("sensorValues") or [] if isinstance(v, dict)]
            when = next((v.get("measuredTime") for v in values if v.get("id") == ANCHOR), None)
            if not when:  # no air temperature: use the latest time among the sensors this source keeps
                when = max((v.get("measuredTime") for v in values
                            if v.get("id") in SENSORS and isinstance(v.get("measuredTime"), str)), default=None)
            if station is None or not when:
                continue  # unknown station, or none of the kept sensors reported
            items[f"fintraffic-weather:{station['id']}:{when}"] = build(station, when, values)
        except (AttributeError, TypeError, ValueError):
            continue  # a malformed station must not block the others
    return [{"key": k, "uri": f"urn:{k}", "data": items[k]} for k in sorted(items)]
