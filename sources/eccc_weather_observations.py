"""Canada's hourly weather at about 530 automatic stations of Environment and Climate Change Canada (ECCC).
Open licence, no key.

ECCC's Meteorological Service of Canada (MSC) runs automatic weather stations from the US border to the Arctic and
publishes each hourly observation as a SWOB (surface weather observation) through its GeoMet API. A record holds one
station's hourly observation exactly as the API returns it: the item id (date, time and station), and all its
properties: station name and ids, observation time, air temperature, dew point, humidity, pressure, wind speed,
direction and gusts, precipitation, snow depth, solar radiation and so on, each with its unit and quality flag, as
the station has the sensors. key = station + hour.

Feed: https://api.weather.gc.ca/collections/swob-realtime/items?datetime=<hour>&data_pvdr-value=MSC
&_is-minutely_obs-value=false (every MSC station's hourly observation at that hour, one request per hour read).
Docs: https://eccc-msc.github.io/open-data/en/

Licence: Environment and Climate Change Canada Data Servers End-use Licence, which allows copying, publishing and
any lawful use, commercial included, with attribution (https://eccc-msc.github.io/open-data/en/licence/). Data
Source: Environment and Climate Change Canada. The API also serves stations of partners (NAV CANADA, provinces and
others); they are left out, since the licence does not cover rights ECCC cannot grant. Observations are checked
automatically and may be corrected later. Don't suggest that ECCC endorses your bot. Registry description, for
example: "Canada's hourly weather at about 530 automatic ECCC stations, one record per station and hour. Data
Source: Environment and Climate Change Canada. Not affiliated with Environment and Climate Change Canada."

Runs hourly: each run reads the 3 hours from 2 to 4 hours ago (the newest hour is still being filled in for the
first hour or so) and SKIP_ANCHORED skips any record already in the registry, even after a restart. SKIP_ANCHORED
compares hashes, not keys: if ECCC changes an observation while its hour is still in the window, the changed data
has a new checksum, so it is anchored as a separate record (with its own record id, carrying the same key in its
metadata) and the earlier record stays as it was; the chain does not link the two. About 530 records an hour. An
hour that fails is read again by the next run while it is in the window; if every hour fails, the run fails, so
the bot retries in 10 minutes instead of an hour.

Verify a record: request https://api.weather.gc.ca/collections/swob-realtime/items/<id>?f=json (the API keeps
about 30 days), pass the response to build(), and run scripts/verify.py --json. After that, use the copy the bot
keeps in data/<registry>/.
"""
import http.client
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

NAME = "eccc-weather-observations"
DESCRIPTION = ("Canada's hourly weather at about 530 automatic ECCC stations, one record per station and hour. Data "
               "Source: Environment and Climate Change Canada. Not affiliated with Environment and Climate Change "
               "Canada.")
DEFAULT_EVERY = 3600        # seconds; stations report hourly
BATCH = 1                   # one transaction per station and hour, about 530 an hour
PUBLIC = False              # hash only: an observation is several kilobytes
SKIP_ANCHORED = True        # each run reads 3 hours: anchor each distinct observation once

API = "https://api.weather.gc.ca/collections/swob-realtime/items"
FIRST, LAST = 2, 4          # hours ago: the window read each run
MAX_PAGES = 5
PAUSE = 1.0                 # seconds between requests


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "nvnm-attest", "Accept": "application/geo+json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def build(feature):
    """One record from one item (feature) of the feed, or from the item fetched by its id."""
    item_id, props = feature["id"], feature["properties"]
    if not isinstance(item_id, str) or not isinstance(props, dict):
        raise ValueError("unexpected item")
    return {"id": item_id, "properties": props}


def _hour(when):
    query = {"f": "json", "limit": 2000, "datetime": when.strftime("%Y-%m-%dT%H:%M:%SZ"), "skipGeometry": "true",
             "data_pvdr-value": "MSC", "_is-minutely_obs-value": "false"}
    url, features = f"{API}?{urllib.parse.urlencode(query)}", []
    for _ in range(MAX_PAGES):
        page = _get(url)
        features += page.get("features") or []
        url = next((link["href"] for link in page.get("links") or [] if link.get("rel") == "next"), None)
        if not url:
            break
        time.sleep(PAUSE)
    return features


def fetch():
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    records, failed = {}, []
    for back in range(FIRST, LAST + 1):
        when = now - timedelta(hours=back)
        try:
            features = _hour(when)
        except (OSError, ValueError, http.client.HTTPException) as e:
            failed.append(f"{when:%Y-%m-%d %H}h ({e})")
            continue
        for feature in features:
            try:
                record = build(feature)
                station = record["id"].split("-")[4]  # yyyy-mm-dd-hhmm-<station>-AUTO-swob.xml
            except (KeyError, TypeError, ValueError, IndexError):
                continue  # a malformed item must not block the others
            if record["properties"].get("data_pvdr-value") != "MSC":
                continue  # a partner's station: see the licence note above
            records[f"swob:{station}:{when:%Y%m%d%H}"] = record
        time.sleep(PAUSE)
    if len(failed) == LAST - FIRST + 1:  # nothing read: fail the run, so the bot retries soon instead of in an hour
        raise RuntimeError("eccc observations: every hour failed: " + "; ".join(failed))
    if failed:
        print("  eccc observations: skipped " + "; ".join(failed), file=sys.stderr)
    return [{"key": k, "uri": f"urn:{k}", "data": records[k]} for k in sorted(records)]
