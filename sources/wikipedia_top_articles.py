"""Wikipedia's most viewed articles each day, top 100 in 12 languages, from the Wikimedia pageviews API. CC0, no key.

Every day Wikimedia publishes the 1,000 most viewed pages of each Wikipedia for the day before. A record holds one
place in one ranking: the Wikipedia (for example en.wikipedia), the day (UTC), the rank, the page title as
published (underscores for spaces; special pages such as Main_Page are included, as published) and its views
across all access methods. key = wiki + day + the first 16 hex digits of the title's SHA-256 (ties share a rank,
so the rank alone isn't unique, and a digest keeps the key short for long or non-Latin titles). This
source keeps the top 100 of 12 large Wikipedias (ties at rank 100 included), about 1,200 records a day: a daily
record of what the world looked up, language by language.

Feed: https://wikimedia.org/api/rest_v1/metrics/pageviews/top/<wiki>/all-access/<yyyy>/<mm>/<dd> (one request per
wiki per day). Docs: https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/

Licence: CC0, public domain dedication ("All Analytics datasets are available under the Creative Commons CC0
dedication", https://dumps.wikimedia.org/other/analytics/). Source: Wikimedia pageviews. Don't suggest that the
Wikimedia Foundation endorses your bot. Registry description, for example: "Wikipedia's most viewed articles each
day, top 100 in 12 languages, from the Wikimedia pageviews API (CC0). Source: Wikimedia pageviews. Not affiliated
with the Wikimedia Foundation."

Runs hourly: each run covers the last two days, so a day's ranking is anchored soon after Wikimedia publishes it
(usually within a day). A published ranking doesn't change, so it is kept in memory and only days not yet published
are requested again; the API rate-limits hard, so requests are spaced a second apart and a 429 is retried once
after the wait the API asks for (Retry-After in seconds or as a date; a wait over a minute is left to the next
run, and no new request is sent until the wait is over). SKIP_ANCHORED skips any record already in the registry,
even after a restart. A day that is not published yet is skipped quietly; a wiki that fails is skipped and the
others still return.

Verify a record: fetch the feed for its wiki and day, pass the article at that rank to build() with the wiki and day,
and run scripts/verify.py --json.
"""
import hashlib
import http.client
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

NAME = "wikipedia-top-articles"
DESCRIPTION = ("Wikipedia's most viewed articles each day, top 100 in 12 languages, from the Wikimedia pageviews API "
               "(CC0). Source: Wikimedia pageviews. Not affiliated with the Wikimedia Foundation.")
DEFAULT_EVERY = 3600        # seconds; each day's ranking appears once, some time the next day
BATCH = 1                   # one transaction per ranked article, about 1,200 a day
PUBLIC = False              # hash only
SKIP_ANCHORED = True        # each run reads the last two days: anchor each place once

API = "https://wikimedia.org/api/rest_v1/metrics/pageviews/top"
WIKIS = ("en.wikipedia", "de.wikipedia", "fr.wikipedia", "es.wikipedia", "ja.wikipedia", "ru.wikipedia",
         "it.wikipedia", "zh.wikipedia", "pt.wikipedia", "pl.wikipedia", "ar.wikipedia", "nl.wikipedia")
TOP = 100
DAYS = 2
PAUSE = 1.0                 # seconds between requests
MAX_WAIT = 60               # longest Retry-After to wait for within a run; longer waits are left to the next run
_published = {}             # (wiki, day) -> that day's ranking, once published (it doesn't change)
_cooldown = 0.0             # time.time() before which no new request is sent, after a 429


def build(wiki, day, article):
    """One record. day is 'YYYY-MM-DD'; article is one item of the feed's articles list."""
    return {
        "wiki": wiki,
        "day": day,
        "rank": int(article["rank"]),
        "article": _title(article["article"]),
        "views": int(article["views"]),
    }


def _title(value):
    if not isinstance(value, str) or not value:
        raise TypeError("article title must be a non-empty string")
    return value


def _top(wiki, day):
    """The day's ranking for one wiki. On 429, waits as long as the API asks and tries once more; if it asks for
    more than MAX_WAIT seconds, gives up for this run instead."""
    url = f"{API}/{wiki}/all-access/{day.replace('-', '/')}"
    for attempt in (1, 2):
        req = urllib.request.Request(url, headers={"User-Agent": "nvnm-attest"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                items = json.loads(r.read().decode("utf-8")).get("items") or []
            return items[0].get("articles") or [] if items else []
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 2:
                raise
            wait = _retry_after(e.headers.get("Retry-After"))
            if wait > MAX_WAIT:
                raise  # the API wants a longer break: skip this ranking, the next run asks again
            time.sleep(wait)


def _retry_after(value):
    """Seconds to wait from a Retry-After header, in seconds or as an HTTP date; at least PAUSE."""
    if not value:
        return PAUSE
    try:
        wait = float(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return PAUSE
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        wait = (when - datetime.now(timezone.utc)).total_seconds()
    return max(wait, PAUSE)


def fetch():
    global _cooldown
    today = datetime.now(timezone.utc).date()
    days = [(today - timedelta(days=back)).isoformat() for back in range(1, DAYS + 1)]
    for old in [k for k in _published if k[1] not in days]:
        del _published[old]  # forget rankings that left the window
    records, failed = {}, []
    for day in days:
        for wiki in WIKIS:
            articles = _published.get((wiki, day))
            if articles is None:
                if time.time() < _cooldown:  # the API asked for a break: only cached rankings this run
                    failed.append(f"{wiki} {day} (rate limited)")
                    continue
                time.sleep(PAUSE)  # stay under the API's rate limit
                try:
                    articles = _published[(wiki, day)] = _top(wiki, day)  # a published day never changes
                except urllib.error.HTTPError as e:
                    if e.code == 429:
                        _cooldown = time.time() + _retry_after(e.headers.get("Retry-After"))
                    if e.code != 404:  # 404: that day isn't published yet
                        failed.append(f"{wiki} {day} ({e})")
                    continue
                except (OSError, ValueError, http.client.HTTPException) as e:
                    failed.append(f"{wiki} {day} ({e})")
                    continue
            for article in articles:
                try:
                    record = build(wiki, day, article)
                except (KeyError, TypeError, ValueError):
                    continue  # a malformed entry must not block the others
                if record["rank"] <= TOP:
                    # a short digest of the title keeps the key and urn small on chain (titles can be long and
                    # non-Latin); the title itself is in the record
                    title = hashlib.sha256(record["article"].encode("utf-8")).hexdigest()[:16]
                    records[f"wikitop:{wiki}:{day}:{title}"] = record
    if failed:
        print("  wikipedia: skipped " + "; ".join(failed[:5]), file=sys.stderr)
    return [{"key": k, "uri": f"urn:{k}", "data": records[k]} for k in sorted(records)]
