"""Switzerland's hourly weather observations from MeteoSwiss, one record per station per hour. CC BY 4.0, no key.

MeteoSwiss runs SwissMetNet, about 160 automatic weather stations across Switzerland, from city rooftops to
alpine peaks, and publishes their measurements as open data. A record holds one station's values for one hour:
the station (MeteoSwiss abbreviation, name, canton, height in metres, latitude, longitude), the hour (UTC) and,
for each parameter the station reported, the value: air temperature 2 m above ground, hourly mean (temp, degC),
relative humidity, hourly mean (humidity, %), wind speed, hourly mean (wind_speed, km/h), wind direction, hourly
mean (wind_dir, deg), highest one-second gust (gust, km/h), precipitation, hourly total (precip, mm), sea-level
pressure QFF, hourly mean (pressure_qff, hPa) and sunshine, hourly total (sunshine, min). A parameter the station
doesn't measure is null. key = station + hour, so each station-hour is anchored once.

Feed: one CSV per station with today's hourly values,
https://data.geo.admin.ch/ch.meteoschweiz.ogd-smn/<abbr>/ogd-smn_<abbr>_h_now.csv (abbr in lower case), and the
station list https://data.geo.admin.ch/ch.meteoschweiz.ogd-smn/ogd-smn_meta_stations.csv. Dataset docs:
https://opendatadocs.meteoswiss.ch/a-data-groundbased/a1-automatic-weather-stations

Licence: CC BY 4.0, commercial use included (https://opendatadocs.meteoswiss.ch/general/terms-of-use). Source:
MeteoSwiss. Don't suggest that MeteoSwiss runs or endorses your bot. Registry description, for example:
"Switzerland's hourly weather observations, one record per station per hour, from MeteoSwiss open data
(CC BY 4.0). Source: MeteoSwiss. Not affiliated with MeteoSwiss."

Runs hourly, anchors once: each run reads the last three hours of today's file (UTC) and SKIP_ANCHORED skips any
station-hour already in the registry, even after a restart. If MeteoSwiss corrects a value, the station-hour is
anchored again with the new data (same key, new hash), so the chain keeps each version. The terms ask users not to
download the same content at a high rate, so keep DEFAULT_EVERY at an hour: the files change once an hour.

Verify a record: download that station's file (h_now for today, h_recent for older days, same folder), build the
record from the row for that hour with build() and run scripts/verify.py --json. If MeteoSwiss has since corrected
a value, use the copy the bot keeps in data/<registry>/.
"""
import csv
import http.client
import io
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

NAME = "meteoswiss-weather-obs"
DESCRIPTION = ("Switzerland's hourly weather observations, one record per station per hour, from MeteoSwiss open "
               "data (CC BY 4.0). Source: MeteoSwiss. Not affiliated with MeteoSwiss.")
DEFAULT_EVERY = 3600        # seconds; the files gain one row per station each hour
BATCH = 1                   # one transaction per station-hour, about 160 an hour
PUBLIC = False              # hash only: keeps metadata small (the data is CC BY 4.0, so True is allowed)
SKIP_ANCHORED = True        # each run reads the last three hours: anchor each version once

BASE = "https://data.geo.admin.ch/ch.meteoschweiz.ogd-smn"
PARAMETERS = {              # MeteoSwiss parameter code -> field name in the record
    "tre200h0": "temp",
    "ure200h0": "humidity",
    "fu3010h0": "wind_speed",
    "dkl010h0": "wind_dir",
    "fu3010h1": "gust",
    "rre150h0": "precip",
    "pp0qffh0": "pressure_qff",
    "sre000h0": "sunshine",
}
HOURS = 3


def _get(url, encoding):
    req = urllib.request.Request(url, headers={"User-Agent": "nvnm-attest"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode(encoding)


def _rows(text):
    return list(csv.DictReader(io.StringIO(text), delimiter=";"))


def _num(value):
    value = (value or "").strip()
    return float(value) if value else None


def _stations():
    """Every SwissMetNet station, by abbreviation. The metadata files are Windows-1252."""
    stations = {}
    for row in _rows(_get(f"{BASE}/ogd-smn_meta_stations.csv", "cp1252")):
        abbr = row.get("station_abbr", "").strip()
        if not abbr:
            continue
        stations[abbr] = {
            "abbr": abbr,
            "name": row.get("station_name"),
            "canton": row.get("station_canton"),
            "height_m": _num(row.get("station_height_masl")),
            "lat": _num(row.get("station_coordinates_wgs84_lat")),
            "lon": _num(row.get("station_coordinates_wgs84_lon")),
        }
    return stations


def _hour(stamp):
    """'11.12.2026 05:00' (UTC) -> '2026-12-11T05:00:00Z'."""
    return datetime.strptime(stamp.strip(), "%d.%m.%Y %H:%M").strftime("%Y-%m-%dT%H:%M:%SZ")


def build(station, rows, since=None):
    """Turn one station's CSV rows into {key: record}, keeping hours at or after `since` (ISO, optional)."""
    records = {}
    for row in rows:
        if row.get("station_abbr", "").strip() != station["abbr"]:
            continue
        when = _hour(row.get("reference_timestamp", ""))
        if since and when < since:
            continue
        obs = {name: _num(row.get(code)) for code, name in PARAMETERS.items()}
        records[f"meteoswiss:{station['abbr']}:{when}"] = {"station": station, "time": when, "obs": obs}
    return records


def fetch():
    stations = _stations()
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    since = (now - timedelta(hours=HOURS - 1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    records, failed = {}, []
    for abbr in sorted(stations):
        low = abbr.lower()
        try:
            text = _get(f"{BASE}/{low}/ogd-smn_{low}_h_now.csv", "cp1252")
            records.update(build(stations[abbr], _rows(text), since))
        except urllib.error.HTTPError as e:
            if e.code != 404:  # 404: a listed station with no file today
                failed.append(f"{abbr} ({e})")
        except (OSError, ValueError, http.client.HTTPException) as e:
            failed.append(f"{abbr} ({e})")  # one bad station must not block the others
    if failed:
        if not records:
            raise RuntimeError("no MeteoSwiss station could be read: " + "; ".join(failed[:5]))
        print(f"  meteoswiss: skipped {len(failed)} station(s) this run: " + "; ".join(failed[:5]), file=sys.stderr)
    return [{"key": k, "uri": f"urn:{k}", "data": records[k]} for k in sorted(records)]
