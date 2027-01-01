"""Download and load match results and odds (football-data.co.uk format)."""
import io
import sys
import urllib.request
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path(__file__).parent / "data"
# Official site first, then a public daily mirror for networks that block it.
SOURCES = [
    ("https://www.football-data.co.uk/mmz4281/{season}/{div}.csv",
     "https://www.football-data.co.uk/fixtures.csv"),
    ("https://raw.githubusercontent.com/maparan1903-bit/futbol-veri-deposu/HEAD/data/fd/{season}/{div}.csv",
     "https://raw.githubusercontent.com/maparan1903-bit/futbol-veri-deposu/HEAD/data/fd/fixtures.csv"),
]
COUNTRY = {
    "E0": "ENG", "E1": "ENG", "E2": "ENG", "E3": "ENG", "SC0": "SCO",
    "D1": "GER", "D2": "GER", "I1": "ITA", "I2": "ITA", "SP1": "ESP", "SP2": "ESP",
    "F1": "FRA", "F2": "FRA", "N1": "NED", "B1": "BEL", "P1": "POR", "T1": "TUR", "G1": "GRE",
}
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


def update():
    """Fetch missing seasons, and always refresh the current season and fixtures."""
    DATA.mkdir(exist_ok=True)
    all_seasons = seasons()
    jobs = [("fixtures.csv", None, None)] + [
        (f"{s}_{d}.csv", s, d) for s in all_seasons for d in COUNTRY
        if s == all_seasons[-1] or not (DATA / f"{s}_{d}.csv").exists()]
    failed, order = [], list(SOURCES)
    for name, s, d in jobs:
        for src in list(order):
            url = src[1] if s is None else src[0].format(season=s, div=d)
            try:
                raw = _get(url)
                if "HomeTeam" not in _parse(raw).columns:
                    raise ValueError("unexpected file content")
            except Exception:
                continue
            (DATA / name).write_bytes(raw)
            order.remove(src)
            order.insert(0, src)  # stay with the source that works
            break
        else:
            failed.append(name)
    print(f"data: {len(jobs) - len(failed)}/{len(jobs)} files refreshed from {order[0][1].split('/')[2]}")
    if failed:
        print("data: NOT refreshed:", ", ".join(failed), file=sys.stderr)
    return failed


def _clean(df):
    df = df[df["Div"].isin(COUNTRY)].dropna(subset=["Date", "HomeTeam", "AwayTeam"]).copy()
    df["Date"] = pd.to_datetime(df["Date"], dayfirst=True, format="mixed")
    df["Country"] = df["Div"].map(COUNTRY)
    return df


def matches():
    frames = []
    for f in sorted(DATA.glob("[0-9]*_*.csv")):
        t = _parse(f.read_bytes())
        frames.append(t.reindex(columns=KEEP).assign(Season=f.name[:4]))
    if not frames:
        raise SystemExit("No data. Run: python agent.py update")
    df = _clean(pd.concat(frames, ignore_index=True)).dropna(subset=["FTHG", "FTAG"])
    return df.sort_values(["Date", "Div", "HomeTeam"], ignore_index=True)


def fixtures():
    df = _clean(_parse((DATA / "fixtures.csv").read_bytes()))
    return df.sort_values(["Date", "Div"], ignore_index=True)


def odds(df, book, market):
    """Odds array. book: 'Avg', 'Max', 'B365', or the closing 'AvgC', 'MaxC'."""
    cols = [book + o for o in MARKETS[market]]
    o = df.reindex(columns=cols).apply(pd.to_numeric, errors="coerce").to_numpy(float, copy=True)
    o[~(o > 1).all(axis=1)] = np.nan
    return o
