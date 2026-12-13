"""Finland's passenger trains, one record per finished train run: on time, late or cancelled. CC BY 4.0, no key.

Fintraffic publishes every train on the Finnish rail network through its open Digitraffic API, with the scheduled
and actual time at each station. A record holds one passenger train's run on one day, once it is over: the train
(number, departure date, type such as IC or Pendolino, category Long-distance or Commuter, commuter line letter,
operator), whether it was cancelled, the first and last station (station short codes), the scheduled and actual
departure from the first station, the scheduled and actual arrival at the last station, the arrival delay in
minutes, the number of passenger stops, the number of cancelled stops and the delay cause codes Fintraffic
recorded along the way. key = departure date + train number, so each run is anchored once. About 1,000 runs a
day, so the chain keeps a day-by-day punctuality record of a whole country's railway.

Feed: https://rata.digitraffic.fi/api/v1/trains/<date> (every train of one departure date; this source reads
today and yesterday, UTC, and keeps passenger trains that have finished). Docs: https://www.digitraffic.fi/en/
Delay cause codes: https://rata.digitraffic.fi/api/v1/metadata/cause-category-codes

Licence: CC BY 4.0, commercial use included (https://www.digitraffic.fi/en/terms-of-service/). Source:
Fintraffic / digitraffic.fi, licence CC 4.0 BY. Records are a summary of the original data (one line per run).
Don't suggest that Fintraffic runs or endorses your bot. Registry description, for example: "Finland's passenger
train runs, one record per finished run with delays and cancellations, from Fintraffic's Digitraffic open data
(CC BY 4.0). Source: Fintraffic / digitraffic.fi. Not affiliated with Fintraffic."

Runs every 15 minutes, anchors once: each run reads two days of trains and SKIP_ANCHORED skips any run already in
the registry, even after a restart. A run counts as finished once it is no longer running, its last scheduled
stop is over an hour ago, and it was cancelled or reported at least one actual time. A time Fintraffic never
received stays null. If Fintraffic later corrects a time, the run is anchored again with the new data (same key,
new hash), so the chain keeps each version.

Verify a record: fetch https://rata.digitraffic.fi/api/v1/trains/<departure date>/<train number> (send
Accept-Encoding: gzip), pass the train object to build() and run scripts/verify.py --json. If Fintraffic has since
corrected a time, use the copy the bot keeps in data/<registry>/.
"""
import gzip
import json
import urllib.request
from datetime import datetime, timedelta, timezone

NAME = "finland-train-runs"
DESCRIPTION = ("Finland's passenger train runs, one record per finished run with delays and cancellations, from "
               "Fintraffic's Digitraffic open data (CC BY 4.0). Source: Fintraffic / digitraffic.fi. Not "
               "affiliated with Fintraffic.")
DEFAULT_EVERY = 900         # seconds; trains finish all day, the API caches for about a minute
BATCH = 1                   # one transaction per train run, about 1,000 a day
PUBLIC = False              # hash only: keeps metadata small (the data is CC BY 4.0, so True is allowed)
SKIP_ANCHORED = True        # each run reads two days of trains: anchor each finished run once

API = "https://rata.digitraffic.fi/api/v1/trains"
PASSENGER = ("Long-distance", "Commuter")
SETTLE = timedelta(hours=1)  # wait this long after the last scheduled stop before a run counts as finished


def _get(url):
    # Digitraffic requires gzip; the Digitraffic-User header identifies the client (no personal data).
    req = urllib.request.Request(url, headers={"User-Agent": "nvnm-attest", "Digitraffic-User": "nvnm-attest",
                                               "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=20) as r:
        body = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
    return json.loads(body.decode("utf-8"))


def finished(train, now):
    """True once the run is over and its times are settled."""
    rows = train.get("timeTableRows") or []
    if not rows or train.get("runningCurrently"):
        return False
    if not train.get("cancelled") and not any(r.get("actualTime") for r in rows):
        return False  # not cancelled but no actual time yet: wait
    last = datetime.strptime(rows[-1]["scheduledTime"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    return now - last >= SETTLE


def build(train):
    """One record from one train object of the API."""
    rows = train.get("timeTableRows") or []
    first, last = rows[0], rows[-1]
    causes = sorted({c.get("thirdCategoryCode") or c.get("detailedCategoryCode") or c.get("categoryCode")
                     for r in rows for c in (r.get("causes") or [])} - {None})
    visits = []  # consecutive rows at one station (arrival, departure) are one visit; loop runs revisit a station
    for r in rows:
        if visits and visits[-1][0].get("stationShortCode") == r.get("stationShortCode"):
            visits[-1].append(r)
        else:
            visits.append([r])
    stops = [v for v in visits if any(r.get("commercialStop") and r.get("trainStopping") for r in v)]
    return {
        "train": train.get("trainNumber"),
        "date": train.get("departureDate"),
        "type": train.get("trainType"),
        "category": train.get("trainCategory"),
        "line": train.get("commuterLineID") or None,
        "operator": train.get("operatorShortCode"),
        "cancelled": bool(train.get("cancelled")),
        "from": first.get("stationShortCode"),
        "to": last.get("stationShortCode"),
        "dep_scheduled": first.get("scheduledTime"),
        "dep_actual": first.get("actualTime"),
        "arr_scheduled": last.get("scheduledTime"),
        "arr_actual": last.get("actualTime"),
        "arr_delay_min": last.get("differenceInMinutes") if last.get("actualTime") else None,  # else a forecast
        "stops": len(stops),
        "cancelled_stops": sum(1 for v in stops if any(r.get("cancelled") for r in v)),
        "causes": causes,
    }


def fetch():
    now = datetime.now(timezone.utc)
    items = {}
    for day in (now - timedelta(days=1), now):
        for train in _get(f"{API}/{day.strftime('%Y-%m-%d')}"):
            try:
                if train.get("trainCategory") not in PASSENGER or not finished(train, now):
                    continue
                record = build(train)
            except (AttributeError, KeyError, TypeError, ValueError):
                continue  # a malformed train must not block the others
            if record["train"] is None or not record["date"]:
                continue  # no identity: can't be keyed or verified
            key = f"fintraffic:{record['date']}:{record['train']}"
            items[key] = record
    return [{"key": k, "uri": f"urn:{k}", "data": items[k]} for k in sorted(items)]
