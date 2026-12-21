"""US river discharge on the hour at about 8,600 USGS stream gauges, in Merkle batches. Public domain, no key.

The US Geological Survey measures how much water flows past about 8,600 stream gauges across the US every
15 minutes and publishes the readings through its water data API. This source keeps the reading on the hour. A
record holds one gauge's discharge at one hour: the USGS site id, the time series id (a few sites have two
discharge series, for example two sensors), the time (UTC), the value and its unit (cubic feet per second), the
approval status ("Provisional" until USGS reviews it) and any qualifier, as USGS published them.
key = site + the first 8 characters of the series id + hour.

Batching: about 8,600 readings an hour would be about 207,000 transactions a day, so this source anchors Merkle
batches of 50 readings (about 173 transactions an hour, 4,150 a day). Every reading stays provable: the bot logs
each reading and its hash in data/<registry>/, and a batch is checked by rebuilding its readings and their root.

Feed: https://api.waterdata.usgs.gov/ogcapi/v0/collections/continuous/items?parameter_code=00060&time=<hour>
(every gauge's discharge at that time, one request per run, following "next" links if there are more than 10,000).
Docs: https://api.waterdata.usgs.gov/docs/ogcapi/

Licence: US government data, public domain ("USGS-authored or produced data and information are considered to be in
the U.S. public domain", https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits).
Source: USGS. The API also serves a few gauges run by partner agencies (site ids not starting with "USGS-"); they
are left out. Readings are provisional when published and may be revised. Don't suggest that USGS endorses your
bot. Registry description, for example: "US river discharge on the hour at about 8,600 USGS stream gauges, in
Merkle batches, from USGS public data. Source: USGS. Not affiliated with USGS."

Runs hourly: each run anchors one hour, the one that started 4 hours earlier, so readings sent late by satellite
are in. The batches are built from that hour's readings sorted by site, so a rerun within the hour rebuilds the
same batches and SKIP_ANCHORED skips them. A reading that arrives or changes after its hour was read is not
anchored, and an hour missed because a run failed is not read again.

Verify a record: take a batch from data/<registry>/<date>.jsonl; for each reading, request the feed with
monitoring_location_id=<site>, parameter_code=00060 and time=<the reading's time>, take the item with the same
time_series_id, rebuild the reading with build(), check its hash
against the log, compute nvnm.merkle_root() over the batch in logged order and run
scripts/verify.py --checksum <root>.
"""
import json
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

NAME = "usgs-river-discharge"
DESCRIPTION = ("US river discharge on the hour at about 8,600 USGS stream gauges, in Merkle batches, from USGS "
               "public data. Source: USGS. Not affiliated with USGS.")
DEFAULT_EVERY = 3600        # seconds; one hour of readings per run
BATCH = 50                  # Merkle batches: about 8,600 readings a run
PUBLIC = False              # hash only
SKIP_ANCHORED = True        # a rerun within the hour rebuilds the same batches: skip them

API = "https://api.waterdata.usgs.gov/ogcapi/v0/collections/continuous/items"
FIELDS = ("monitoring_location_id", "time_series_id", "time", "value", "unit_of_measure", "approval_status",
          "qualifier")
LAG = timedelta(hours=4)    # how long after an hour its readings are read
MAX_PAGES = 5


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "nvnm-attest", "Accept": "application/geo+json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def build(feature):
    """One record from one item of the feed's features list."""
    p = feature["properties"]
    site, series = p["monitoring_location_id"], p["time_series_id"]
    if not isinstance(site, str) or not site or not isinstance(series, str) or not series:
        raise ValueError("missing site or series id")
    return {
        "site": site,
        "series": series,
        "time": p["time"],
        "value": p["value"],
        "unit": p["unit_of_measure"],
        "approval": p["approval_status"],
        "qualifier": p["qualifier"],
    }


def fetch():
    hour = (datetime.now(timezone.utc) - LAG).replace(minute=0, second=0, microsecond=0)
    query = {"f": "json", "limit": 10000, "parameter_code": "00060", "time": hour.strftime("%Y-%m-%dT%H:%M:%SZ"),
             "properties": ",".join(FIELDS), "skipGeometry": "true"}
    url, records = f"{API}?{urllib.parse.urlencode(query)}", {}
    for _ in range(MAX_PAGES):
        page = _get(url)
        for feature in page.get("features") or []:
            try:
                record = build(feature)
            except (KeyError, TypeError, ValueError):
                continue  # a malformed item must not block the others
            if not record["site"].startswith("USGS-"):
                continue  # a partner agency's gauge: only USGS's own data is covered by its public domain notice
            site = record["site"].removeprefix("USGS-")
            records[f"usgsq:{site}:{record['series'][:8]}:{hour.strftime('%Y%m%d%H')}"] = record
        url = next((link["href"] for link in page.get("links") or [] if link.get("rel") == "next"), None)
        if not url:
            break
    return [{"key": k, "uri": f"urn:{k}", "data": records[k]} for k in sorted(records)]
