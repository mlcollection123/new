"""Live scores from ESPN's public scoreboard. It is undocumented, so it may change without notice."""
import json
import re
import unicodedata
import urllib.request
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from zoneinfo import ZoneInfo

import leagues

URL = "https://site.api.espn.com/apis/site/v2/sports/soccer/all/scoreboard"
UK, UTC = ZoneInfo("Europe/London"), ZoneInfo("UTC")


def scoreboard(day=""):
    """Every match of one ESPN day (US Eastern), YYYYMMDD. No day means today."""
    with urllib.request.urlopen(URL + (f"?dates={day}" if day else ""), timeout=40) as r:
        events = json.load(r)["events"]
    out = []
    for e in events:
        side = {c["homeAway"]: c for c in e["competitions"][0]["competitors"]}
        lid = re.search(r"~l:(\d+)", e["uid"])
        out.append({"id": e["id"], "lid": lid[1] if lid else "",
                    "start": datetime.strptime(e["date"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=UTC),
                    "state": e["status"]["type"]["state"], "detail": e["status"]["type"]["shortDetail"],
                    "home": side["home"]["team"]["displayName"], "away": side["away"]["team"]["displayName"],
                    "score": "v" if re.search("POSTPONED|CANCEL|ABANDON", e["status"]["type"]["name"]) else
                    f"{side['home'].get('score', '')}-{side['away'].get('score', '')}"})
    return out


def _words(name):
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return [w for w in re.findall(r"[a-z0-9]+", name) if w not in {"fc", "cf", "afc", "sc", "ac", "de", "club"}]


def _alike(a, b):
    """0 to 1. Word by word, so that 'Man United' fits 'Manchester United'."""
    a, b = _words(a), _words(b)
    if not a or not b:
        return 0
    return sum(max(1 if y.startswith(x) or x.startswith(y) else SequenceMatcher(None, x, y).ratio() for y in b)
               for x in a) / len(a)


def link(cards):
    """Add the ESPN match id to each card: same league, close kickoff, best-fitting team names."""
    espn = {d: v[2] for d, v in (leagues.MAIN | leagues.EXTRA).items()}
    days = {(datetime.fromisoformat(c["date"]) - timedelta(days=k)).strftime("%Y%m%d") for c in cards for k in (0, 1)}
    events = []
    for day in sorted(days):
        try:
            events += scoreboard(day)
        except Exception as e:
            print(f"live scores: could not load {day} ({e})")
    pairs = []
    for n, c in enumerate(cards):
        t = datetime.fromisoformat(f"{c['date']} {c['time'] or '12:00'}").replace(tzinfo=UK)
        for e in events:
            if e["lid"] == espn[c["div"]] and abs(e["start"] - t) < timedelta(hours=14):
                h, a = _alike(c["home"], e["home"]), _alike(c["away"], e["away"])
                fit, best = min(h, a), max(h, a)
                total = h + a + (abs(e["start"] - t) < timedelta(hours=1))
                # One sure team at the same kickoff is enough: a team plays only once at a time.
                if fit > 0.4 or (best > 0.9 and abs(e["start"] - t) < timedelta(minutes=30)):
                    pairs.append((total, n, e["id"]))
    used = set()
    for _, n, i in sorted(pairs, reverse=True):
        if "espn" not in cards[n] and i not in used:
            cards[n]["espn"] = i
            used.add(i)
    missed = [f"{c['home']} v {c['away']} ({c['div']})" for c in cards if "espn" not in c]
    print(f"live scores: {len(cards) - len(missed)}/{len(cards)} matches linked" + (f", not linked: {', '.join(missed)}" if missed else ""))


def show(everything=False):
    rows = [e for e in scoreboard() if everything or e["state"] == "in"]
    if not rows:
        print("No match is live now. Use --all for today's other matches.")
    league = None
    for e in sorted(rows, key=lambda e: (leagues.ESPN.get(e["lid"], "Other"), e["start"])):
        name = leagues.ESPN.get(e["lid"], "Other")
        if name != league:
            print(f"\n{name}")
            league = name
        when = e["start"].astimezone(UK).strftime("%H:%M") if e["state"] == "pre" else e["detail"]
        print(f"  {when:>8}  {e['home']} {'v' if e['state'] == 'pre' else e['score']} {e['away']}")
