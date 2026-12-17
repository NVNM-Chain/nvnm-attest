"""The Netherlands' water levels against NAP, every 10 minutes at about 300 gauges, from Rijkswaterstaat. CC0, no key.

Rijkswaterstaat measures water levels along the Dutch coast, rivers, lakes and canals and publishes them through
its open water data API. Levels are given in centimetres against NAP (Normaal Amsterdams Peil, the Dutch reference
level), so a negative value means below NAP. A record holds one gauge's 10-minute reading: the location
(Rijkswaterstaat code, name, latitude, longitude), the device code (some locations have two or three gauges),
the time (UTC), the level (level_cm), and the status (Ongecontroleerd = not yet checked, Gecontroleerd = checked,
Definitief = final) and quality code Rijkswaterstaat gives the reading. Only the standard 10-minute mean
(method F007) is kept. key = location + device + time.

Batching: about 300 readings every 10 minutes would be about 43,000 transactions a day, so this source anchors
Merkle batches of 50 readings (about 6 transactions a run, 860 a day). Every reading stays provable: the bot logs
each reading and its hash in data/<registry>/, and a batch is checked by rebuilding its readings and their root.

Feed: POST https://ddapi20-waterwebservices.rijkswaterstaat.nl/ONLINEWAARNEMINGENSERVICES/OphalenLaatsteWaarnemingen
(latest reading per gauge) with the water level locations from
POST https://ddapi20-waterwebservices.rijkswaterstaat.nl/METADATASERVICES/OphalenCatalogus (fetched once a day).
Docs: https://rijkswaterstaatdata.nl/waterdata/

Licence: CC0 1.0, public domain dedication (dataset "Fysische en chemische parameters LMW",
https://data.overheid.nl/dataset/76346-fysische-en-chemische-parameters-lmw). Source: Rijkswaterstaat. Readings are
mostly unchecked when published and may be corrected later. Don't suggest that Rijkswaterstaat endorses your bot.
Registry description, for example: "The Netherlands' water levels against NAP, every 10 minutes at about 300 gauges
in Merkle batches, from Rijkswaterstaat open data (CC0). Source: Rijkswaterstaat. Not affiliated with
Rijkswaterstaat."

Runs every 10 minutes: each run reads every gauge's latest reading. SKIP_ANCHORED skips a batch already on chain,
for example after a restart within the 10 minutes (the same readings give the same batches). Readings older than a
day are left out (gauges out of service). A run that fails reads the then latest readings when retried, so the
readings in between are not anchored.

Verify a record: take a batch from data/<registry>/<date>.jsonl; for each reading, POST to
.../ONLINEWAARNEMINGENSERVICES/OphalenWaarnemingen with the location code, Grootheid WATHTE and Periode set to the
reading's time, pick the series with the same device and method F007, rebuild the reading with build(), check its
hash against the log, compute nvnm.merkle_root() over the batch in logged order and run
scripts/verify.py --checksum <root>.
"""
import json
import math
import time
import urllib.request
from datetime import datetime, timedelta, timezone

NAME = "netherlands-water-levels"
DESCRIPTION = ("The Netherlands' water levels against NAP, every 10 minutes at about 300 gauges in Merkle batches, "
               "from Rijkswaterstaat open data (CC0). Source: Rijkswaterstaat. Not affiliated with Rijkswaterstaat.")
DEFAULT_EVERY = 600         # seconds; gauges publish a 10-minute mean
BATCH = 50                  # Merkle batches: about 300 readings a run
PUBLIC = False              # hash only
SKIP_ANCHORED = True        # a restart within 10 minutes rebuilds the same batches: skip them

BASE = "https://ddapi20-waterwebservices.rijkswaterstaat.nl"
WATER_LEVEL = {"Compartiment": {"Code": "OW"}, "Grootheid": {"Code": "WATHTE"}}
METHOD = "other:F007"       # arithmetic mean over the previous and next 5 minutes
MAX_AGE = timedelta(days=1)
MISSING = 999999999         # Rijkswaterstaat's code for a missing value
_locations = {"codes": [], "at": 0.0}


def _post(path, body):
    req = urllib.request.Request(f"{BASE}/{path}", data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "User-Agent": "nvnm-attest"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def _water_level_locations():
    """Codes of every location with a surface water level series, from the catalogue; cached for a day."""
    if _locations["codes"] and time.time() - _locations["at"] < 86400:
        return _locations["codes"]
    cat = _post("METADATASERVICES/OphalenCatalogus",
                {"CatalogusFilter": {"Grootheden": True, "Compartimenten": True}})
    meta = {m.get("AquoMetadata_MessageID") for m in cat.get("AquoMetadataLijst", [])
            if (m.get("Grootheid") or {}).get("Code") == "WATHTE"
            and (m.get("Compartiment") or {}).get("Code") == "OW"}
    ids = {p.get("Locatie_MessageID") for p in cat.get("AquoMetadataLocatieLijst", [])
           if p.get("AquoMetaData_MessageID") in meta}
    codes = sorted({loc["Code"] for loc in cat.get("LocatieLijst", []) if loc.get("Locatie_MessageID") in ids})
    _locations.update(codes=codes, at=time.time())
    return codes


def build(series, measurement):
    """One record from one series (an item of WaarnemingenLijst) and one of its measurements."""
    loc, meta = series["Locatie"], series["AquoMetadata"]
    value = float(measurement["Meetwaarde"]["Waarde_Numeriek"])
    if not math.isfinite(value) or abs(value) >= MISSING:
        raise ValueError("missing or non-finite level")
    when = datetime.fromisoformat(measurement["Tijdstip"]).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    info = measurement.get("WaarnemingMetadata") or {}
    return {
        "location": loc["Code"],
        "name": loc.get("Naam"),
        "lat": loc.get("Lat"),
        "lon": loc.get("Lon"),
        "device": meta["MeetApparaat"]["Code"],
        "time": when,
        "level_cm": value,
        "status": info.get("Statuswaarde"),
        "quality": info.get("Kwaliteitswaardecode"),
    }


def fetch():
    codes = _water_level_locations()
    data = _post("ONLINEWAARNEMINGENSERVICES/OphalenLaatsteWaarnemingen",
                 {"LocatieLijst": [{"Code": c} for c in codes],
                  "AquoPlusWaarnemingMetadataLijst": [{"AquoMetadata": WATER_LEVEL}]})
    cutoff = datetime.now(timezone.utc) - MAX_AGE
    items = {}
    for series in data.get("WaarnemingenLijst") or []:
        try:
            meta = series["AquoMetadata"]
            if (meta["Hoedanigheid"]["Code"] != "NAP" or meta["Eenheid"]["Code"] != "cm"
                    or meta["WaardeBepalingsMethode"]["Code"] != METHOD):
                continue
            for m in series.get("MetingenLijst") or []:
                if datetime.fromisoformat(m["Tijdstip"]) < cutoff:
                    continue  # gauge out of service
                record = build(series, m)
                items[f"rws:{record['location']}:{record['device']}:{record['time']}"] = record
        except (AttributeError, KeyError, TypeError, ValueError):
            continue  # a malformed series must not block the others
    return [{"key": k, "uri": f"urn:{k}", "data": items[k]} for k in sorted(items)]
