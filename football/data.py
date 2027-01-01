"""Download and load match results and odds (football-data.co.uk format)."""
import io
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

import leagues

DATA = Path(__file__).parent / "data"
SITE = "https://football-data.co.uk/"
# Third-party copy of part of the site, used only when the site itself fails.
MIRROR = "https://raw.githubusercontent.com/maparan1903-bit/futbol-veri-deposu/HEAD/data/fd/"
COUNTRY = {d: v[0] for d, v in leagues.MAIN.items()} | {d: d for d in leagues.EXTRA}
FIRST_SEASON = 2019
# Column order is the outcome order everywhere: home, draw, away / over, under.
MARKETS = {"1X2": ["H", "D", "A"], "OU2.5": [">2.5", "<2.5"]}

KEEP = ["Div", "Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "HST", "AST",
        "HTHG", "HTAG", "HS", "AS", "HC", "AC", "HF", "AF", "HY", "AY", "HR", "AR", "Referee", "Time"] + [
    b + o for b in ("Avg", "Max", "B365", "AvgC") for m in MARKETS.values() for o in m]


def seasons(today=None):
    today = today or date.today()
    last = today.year if today.month >= 7 else today.year - 1
    return [f"{y % 100:02d}{(y + 1) % 100:02d}" for y in range(FIRST_SEASON, last + 1)]


def _get(url):
    with urllib.request.urlopen(url, timeout=40) as r:
        return r.read()


def _parse(raw):
    for enc in ("utf-8-sig", "latin-1"):
        try:
            return pd.read_csv(io.BytesIO(raw), encoding=enc, on_bad_lines="skip")
        except UnicodeDecodeError:
            continue
    raise ValueError("cannot decode CSV")


def _refresh(job):
    name, urls = job
    for url in urls:
        try:
            raw = _get(url)
            if not {"HomeTeam", "Home"} & set(_parse(raw).columns):
                raise ValueError("unexpected file content")
        except Exception:
            continue
        (DATA / name).write_bytes(raw)
        return name, url
    return name, None


def update():
    """Fetch missing seasons, and always refresh the current season and fixtures."""
    DATA.mkdir(exist_ok=True)
    every = seasons()
    jobs = [("fixtures.csv", [SITE + "fixtures.csv", MIRROR + "fixtures.csv"]),
            ("fixtures_extra.csv", [SITE + "new_league_fixtures.csv"])]
    jobs += [(f"{s}_{d}.csv", [f"{SITE}mmz4281/{s}/{d}.csv", f"{MIRROR}{s}/{d}.csv"])
             for s in every for d in leagues.MAIN if s == every[-1] or not (DATA / f"{s}_{d}.csv").exists()]
    jobs += [(f"extra_{d}.csv", [f"{SITE}new/{d}.csv"]) for d in leagues.EXTRA]
    with ThreadPoolExecutor(4) as pool:
        done = list(pool.map(_refresh, jobs))
    failed = [n for n, url in done if url is None]
    mirrored = sum(url is not None and url.startswith(MIRROR) for _, url in done)
    print(f"data: {len(done) - len(failed)}/{len(done)} files refreshed" + (f", {mirrored} from the mirror" if mirrored else ""))
    if failed:
        print("data: NOT refreshed:", ", ".join(failed), file=sys.stderr)
    return failed


def _clean(df):
    df = df[df["Div"].isin(COUNTRY)].dropna(subset=["Date", "HomeTeam", "AwayTeam"]).copy()
    df["Date"] = pd.to_datetime(df["Date"], dayfirst=True, format="mixed")
    df["Country"] = df["Div"].map(COUNTRY)
    return df


def _extra(raw):
    """Bring a one-file league into the same columns."""
    t = _parse(raw)
    code = {v[0]: d for d, v in leagues.EXTRA.items()}
    t = t.rename(columns={"Home": "HomeTeam", "Away": "AwayTeam", "HG": "FTHG", "AG": "FTAG", "Season": "Comp"})
    return _clean(t.assign(Div=t["Country"].str.strip().map(code)))


def matches():
    """Played matches. Season is the July-June year, used to split tests. Comp is the league's own season."""
    frames = []
    for f in sorted(DATA.glob("[0-9]*_*.csv")):
        t = _clean(_parse(f.read_bytes()))
        frames.append(t.reindex(columns=KEEP + ["Country"]).assign(Season=f.name[:4], Comp=f.name[:4]))
    for f in sorted(DATA.glob("extra_*.csv")):
        t = _extra(f.read_bytes())
        t = t[t["Date"] >= f"{FIRST_SEASON}-07-01"]
        y = t["Date"].dt.year - (t["Date"].dt.month < 7)
        code = (y % 100).map("{:02d}".format) + ((y + 1) % 100).map("{:02d}".format)
        frames.append(t.reindex(columns=KEEP + ["Country"]).assign(Season=code, Comp=t["Comp"].astype(str)))
    if not frames:
        raise SystemExit("No data. Run: python agent.py update")
    df = pd.concat(frames, ignore_index=True).dropna(subset=["FTHG", "FTAG"])
    return df.sort_values(["Date", "Div", "HomeTeam"], ignore_index=True)


def fixtures():
    frames = [_clean(_parse((DATA / "fixtures.csv").read_bytes()))]
    if (DATA / "fixtures_extra.csv").exists():
        frames.append(_extra((DATA / "fixtures_extra.csv").read_bytes()))
    return pd.concat(frames, ignore_index=True).sort_values(["Date", "Div"], ignore_index=True)


def odds(df, book, market):
    """Odds array. book: 'Avg', 'Max', 'B365', or the closing 'AvgC', 'MaxC'."""
    cols = [book + o for o in MARKETS[market]]
    o = df.reindex(columns=cols).apply(pd.to_numeric, errors="coerce").to_numpy(float, copy=True)
    o[~(o > 1).all(axis=1)] = np.nan
    return o
