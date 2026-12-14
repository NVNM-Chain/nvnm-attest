"""Great Britain's electricity grid frequency, one record per minute: the four 15-second readings. Open, no key.

The GB grid runs at a nominal 50 Hz. Its frequency moves with the balance of supply and demand every second: it dips
when a power station trips or demand jumps, and rises when there is too much generation. A record holds one minute
(UTC) of the system frequency published by Elexon: the minute, the four readings in Hz at :00, :15, :30 and :45
seconds (null if a reading is missing), and their minimum and maximum. key = minute, so each minute is anchored
once. 1,440 records a day: a minute-by-minute record of how close Britain's grid ran to 50 Hz.

Feed: https://data.elexon.co.uk/bmrs/api/v1/system/frequency?from=<ISO>&to=<ISO>&format=json (dataset FREQ,
from and to both inclusive). Docs: https://bmrs.elexon.co.uk/api-documentation

Licence: Elexon's licence to use BMRS open data, commercial use and republishing included
(https://www.elexon.co.uk/bsc/data/balancing-mechanism-reporting-agent/copyright-licence-bmrs-data/).
Attribution: Contains BMRS data (c) Elexon Limited copyright and database right 2026. The data is provided as is.
Don't suggest any official status or that Elexon endorses your bot. Registry description, for example: "Great
Britain's grid frequency, one record per minute with four 15-second readings, from Elexon BMRS open data. Contains
BMRS data (c) Elexon Limited copyright and database right 2026. Not affiliated with Elexon."

Runs every 5 minutes, anchors once: each run reads the last 30 minutes and SKIP_ANCHORED skips any record already
in the registry, even after a restart. A minute is anchored once all four readings are in, or once it is 10 minutes
old (readings still missing then are null; a minute with no readings at all is anchored with all nulls, so gaps in
the feed are on the record too). If a missing reading arrives later, or Elexon corrects one, that minute is
anchored again with the new data (same key, new hash), so the chain keeps each version.

Verify a record: request the feed with from=<minute> and to=<minute + 45 s>, pass the readings to build() and run
scripts/verify.py --json. If Elexon has since corrected a reading, use the copy the bot keeps in data/<registry>/.
"""
import json
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

NAME = "gb-grid-frequency"
DESCRIPTION = ("Great Britain's grid frequency, one record per minute with four 15-second readings, from Elexon "
               "BMRS open data. Contains BMRS data (c) Elexon Limited copyright and database right "
               f"{datetime.now().year}. Not affiliated with Elexon.")
DEFAULT_EVERY = 300         # seconds; readings arrive every 15 s, a run picks up the finished minutes
BATCH = 1                   # one transaction per minute, 1,440 a day
PUBLIC = False              # hash only (the data is openly licensed, so True is allowed)
SKIP_ANCHORED = True        # each run reads the last 30 minutes: anchor each version of a minute once

API = "https://data.elexon.co.uk/bmrs/api/v1/system/frequency"
WINDOW = timedelta(minutes=30)
SETTLE = timedelta(minutes=10)  # anchor a minute with a missing reading once it is this old
FMT = "%Y-%m-%dT%H:%M:%SZ"


def build(minute, readings):
    """One record. minute is 'YYYY-MM-DDTHH:MM:00Z'; readings maps 'YYYY-MM-DDTHH:MM:SSZ' to a frequency in Hz."""
    start = datetime.strptime(minute, FMT)
    hz = [readings.get((start + timedelta(seconds=s)).strftime(FMT)) for s in (0, 15, 30, 45)]
    present = [f for f in hz if f is not None]
    return {
        "minute": minute,
        "hz": hz,
        "min": min(present) if present else None,
        "max": max(present) if present else None,
    }


def fetch():
    now = datetime.now(timezone.utc).replace(microsecond=0)
    since = (now - WINDOW).replace(second=0)  # start on a whole minute, so the first minute isn't cut short
    query = urllib.parse.urlencode({"from": since.strftime(FMT), "to": now.strftime(FMT), "format": "json"})
    req = urllib.request.Request(f"{API}?{query}", headers={"User-Agent": "nvnm-attest"})
    with urllib.request.urlopen(req, timeout=20) as r:
        rows = json.loads(r.read().decode("utf-8")).get("data", [])
    readings = {}
    for row in rows:
        when, value = row.get("measurementTime"), row.get("frequency")
        if isinstance(when, str) and isinstance(value, (int, float)) and not isinstance(value, bool):
            readings[when] = float(value)
    items = []
    minutes = int((now - since).total_seconds() // 60)  # every whole minute in the window, readings or not
    for minute in ((since + timedelta(minutes=i)).strftime(FMT) for i in range(minutes)):
        record = build(minute, readings)
        start = datetime.strptime(minute, FMT).replace(tzinfo=timezone.utc)
        complete = None not in record["hz"]
        if start + timedelta(minutes=1) > now or (not complete and now - start < SETTLE):
            continue  # the minute isn't over yet, or a reading may still arrive
        items.append({"key": f"gbfreq:{minute}", "uri": f"urn:gbfreq:{minute}", "data": record})
    return items
