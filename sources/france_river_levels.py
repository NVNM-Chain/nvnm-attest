"""France's river water levels, one reading per gauge per hour, from Hub'Eau's real-time hydrometry API. Open licence.

France's national hydrometric network (the gauges behind its flood warnings) reports water levels every 5 to 60
minutes, and Hub'Eau publishes them as open data. A record holds one gauge's water level at one full hour (UTC):
the station code (code_station), its latitude and longitude, the time, the level in millimetres (level_mm), and the
status and qualification codes Hub'Eau gives the reading (status 4 = raw, not yet validated; qualification 16 = not
qualified). key = station + hour. About 2,800 gauges report at each full hour, including the overseas departments.

Batching: one transaction per gauge would be about 67,000 a day, so this source anchors Merkle batches of 50
readings (about 56 transactions an hour, 1,350 a day). Every reading stays provable: the bot logs each reading and
its hash in data/<registry>/, and a batch is checked by rebuilding its readings and their Merkle root.

Feed: https://hubeau.eaufrance.fr/api/v2/hydrometrie/observations_tr?grandeur_hydro=H&date_debut_obs=<hour>
&date_fin_obs=<hour>&size=20000 (one request per run). Docs: https://hubeau.eaufrance.fr/page/api-hydrometrie
Station names and rivers: https://hubeau.eaufrance.fr/api/v2/hydrometrie/referentiel/stations?code_station=<code>

Licence: Licence Ouverte / Etalab open licence, reuse allowed including commercial, citing the author
(https://hubeau.eaufrance.fr/page/conditions-generales, https://www.etalab.gouv.fr/licence-ouverte-open-licence).
Source: Hub'Eau (eaufrance), French hydrometric network. Readings are raw and may be corrected later. Don't
suggest that the data producers endorse your bot. Registry description, for example: "France's river water
levels, one reading per gauge per hour in Merkle batches, from Hub'Eau real-time hydrometry (Licence Ouverte /
Etalab). Source: Hub'Eau (eaufrance). Not affiliated with Hub'Eau or eaufrance."

Runs hourly: each run reads the hour before the last full hour, so slower gauges have reported. SKIP_ANCHORED
skips a batch already on chain, for example after a restart within the hour (the same readings give the same
batches). If a reading is corrected later, it is not anchored again: the source reads each hour once.

Gaps: a run that fails (feed down, or the chain unreachable) is retried by the bot about 10 minutes later. If the
retry falls in the next hour it reads that hour instead, so the failed hour is skipped, or kept only in the batches
that landed before the failure. The source reads one hour per run on purpose: returning several hours would make
batches straddle hours and change on every run, so each reading would be anchored several times over.

Verify a record: take a batch from data/<registry>/<date>.jsonl, fetch the feed for its hour, pass each row of
the batch's stations to build(), check that each rebuilt reading hashes to its logged hash, compute the Merkle root
with nvnm.merkle_root() in the logged order and run scripts/verify.py --checksum <root>. Hub'Eau keeps about one
month of real-time history.
"""
import json
import math
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

NAME = "france-river-levels"
DESCRIPTION = ("France's river water levels, one reading per gauge per hour in Merkle batches, from Hub'Eau "
               "real-time hydrometry (Licence Ouverte / Etalab). Source: Hub'Eau (eaufrance). Not affiliated with "
               "Hub'Eau or eaufrance.")
DEFAULT_EVERY = 3600        # seconds; one full hour of readings per run
BATCH = 50                  # Merkle batches: about 2,800 readings a run would be too many single transactions
PUBLIC = False              # hash only
SKIP_ANCHORED = True        # a restart within the hour rebuilds the same batches: skip them

API = "https://hubeau.eaufrance.fr/api/v2/hydrometrie/observations_tr"
FIELDS = "code_station,date_obs,resultat_obs,longitude,latitude,code_statut,code_qualification_obs"
FMT = "%Y-%m-%dT%H:%M:%SZ"


def build(row):
    """One record from one row of the feed. Raises ValueError for a level that isn't a finite number."""
    level = float(row["resultat_obs"])
    if not math.isfinite(level):
        raise ValueError("level is not a finite number")
    return {
        "station": row["code_station"],
        "lat": row.get("latitude"),
        "lon": row.get("longitude"),
        "time": row["date_obs"],
        "level_mm": level,
        "status": row.get("code_statut"),
        "qualification": row.get("code_qualification_obs"),
    }


def fetch():
    hour = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
    stamp = hour.strftime(FMT)
    query = urllib.parse.urlencode({"grandeur_hydro": "H", "date_debut_obs": stamp, "date_fin_obs": stamp,
                                    "size": 20000, "fields": FIELDS})
    req = urllib.request.Request(f"{API}?{query}", headers={"User-Agent": "nvnm-attest"})
    with urllib.request.urlopen(req, timeout=20) as r:
        rows = json.loads(r.read().decode("utf-8")).get("data", [])
    items = {}
    for row in rows:
        try:
            record = build(row)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue  # a malformed row must not block the others
        if record["time"] != stamp or not record["station"]:
            continue
        items[f"hubeau:{record['station']}:{stamp}"] = record
    return [{"key": k, "uri": f"urn:{k}", "data": items[k]} for k in sorted(items)]
