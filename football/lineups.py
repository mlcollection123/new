"""Research: do lineups, absences and European fatigue improve predictions? Top five leagues.

Lineup data: 11footy (https://github.com/fm-devlab/11footy-dataset), CC BY-NC 4.0, non-commercial use only.
This does not feed live predictions: the only release so far is from 10 November 2026.
"""
import hashlib
import lzma
import sqlite3
import urllib.request
from collections import Counter, defaultdict, deque
from concurrent.futures import ProcessPoolExecutor

import leagues  # first: it limits numpy to one thread per process
import numpy as np
import pandas as pd

import backtest
import data
import factors
import model

URL = "https://github.com/fm-devlab/11footy-dataset/releases/download/11footy-2026-11-10/"
DIR = data.DATA / "footy"
FILES = {"E0": "england.premier-league", "SP1": "spain.la-liga", "D1": "germany.bundesliga",
         "I1": "italy.serie-a", "F1": "france.ligue-1"}
CUPS = ["european-cups.champions-league", "european-cups.europa-league", "european-cups.conference-league"]
GROUPS = {
    "European fatigue": ["rest_all", "games14_all", "europe_before", "europe_after"],
    "absent from last squad": ["out_share", "out_goals", "sent_off"],
    "starting lineup": ["regulars", "missing_goals", "missing_def", "new_keeper", "changes", "xi_value"],
}
NAMES = [f for g in GROUPS.values() for f in g]


def download():
    DIR.mkdir(parents=True, exist_ok=True)
    missing = [f for f in [*FILES.values(), *CUPS] if not (DIR / f"{f}.db").exists()]
    if not missing:
        return
    sums = dict(reversed(x.split()) for x in data._get(URL + "SHA256SUMS").decode().splitlines() if x.strip())
    for f in missing:
        raw = urllib.request.urlopen(URL + f + ".db.xz", timeout=300).read()
        if hashlib.sha256(raw).hexdigest() != sums[f + ".db.xz"]:
            raise SystemExit(f"checksum mismatch: {f}")
        (DIR / f"{f}.db").write_bytes(lzma.decompress(raw))


def _read(f, sql):
    con = sqlite3.connect(f"file:{DIR / (f + '.db')}?mode=ro", uri=True)
    try:
        return pd.read_sql(sql, con)
    finally:
        con.close()


MATCHES = """SELECT match_id, local_date, home_team_id h, away_team_id a, home_goals gh, away_goals ga, status
             FROM matches WHERE local_date >= '2019-07-01'"""
PLAYERS = """SELECT p.match_id, p.team_id, p.player_id, p.started, p.on_bench, p.minutes_played, p.position_group,
             p.sent_off, COALESCE(s.goals, 0) + COALESCE(s.assists, 0) ga
             FROM match_players p JOIN matches m USING (match_id)
             LEFT JOIN player_match_statistics s USING (match_id, team_id, player_id)
             WHERE m.local_date >= '2019-07-01' AND m.status = 'played'"""


def link(df, ms):
    """Match ids for one league. Teams are paired by how often date and score agree."""
    votes, by_day = Counter(), defaultdict(list)
    for r in ms.itertuples():
        by_day[r.local_date, r.gh, r.ga].append(r)
    keys = list(zip(df["Date"].dt.strftime("%Y-%m-%d"), df["FTHG"], df["FTAG"], df["HomeTeam"], df["AwayTeam"]))
    for d, gh, ga, h, a in keys:
        for r in by_day[d, gh, ga]:
            votes[h, r.h] += 1
            votes[a, r.a] += 1
    team, used = {}, set()
    for (name, tid), _ in votes.most_common():
        if name not in team and tid not in used:
            team[name] = tid
            used.add(tid)
    ids = defaultdict(list)
    for r in ms.itertuples():
        ids[r.h, r.a].append((pd.Timestamp(r.local_date), r.match_id))
    out = []
    for d, _, _, h, a in keys:
        near = [i for t, i in ids[team.get(h), team.get(a)] if abs((t - pd.Timestamp(d)).days) <= 1]
        out.append(near[0] if near else -1)
    return np.array(out)


def _league(job):
    div, df, xg, cups = job
    ms = _read(FILES[div], MATCHES)
    mid = link(df, ms)
    info = ms.set_index("match_id")
    sheets = {k: list(g.itertuples()) for k, g in _read(FILES[div], PLAYERS).groupby(["match_id", "team_id"])}
    dates = defaultdict(list)  # every match of a team, league and Europe
    for src, euro in ((ms, False), (cups, True)):
        for r in src.itertuples():
            for t in (r.h, r.a):
                dates[t].append((pd.Timestamp(r.local_date).toordinal(), euro))
    F = np.full((len(df), 2, len(NAMES)), np.nan)
    hist = defaultdict(lambda: deque(maxlen=10))
    value = defaultdict(lambda: [0.0, 0])
    season_of = {}
    for n in range(len(df)):  # date order; a team plays at most once a day
        if mid[n] < 0:
            continue
        r, day = info.loc[mid[n]], df["Date"].iat[n].toordinal()
        season = df["Season"].iat[n]
        teams = (r.h, r.a)
        for s, t in enumerate(teams):
            if season_of.get(t) != season:  # squads change in summer
                hist[t].clear()
                season_of[t] = season
            f = dict.fromkeys(NAMES, np.nan)
            past = [d for d, _ in dates[t] if d < day]
            f["rest_all"] = min(day - max(past), 14) if past else np.nan
            f["games14_all"] = sum(day - d <= 14 for d in past)
            f["europe_before"] = any(e and 0 < day - d <= 4 for d, e in dates[t])
            f["europe_after"] = any(e and 0 < d - day <= 4 for d, e in dates[t])
            xi = [p for p in sheets.get((mid[n], t), []) if p.started]
            if len(hist[t]) >= 3 and len(xi) == 11:
                mins, goals, pos = Counter(), Counter(), {}
                for sheet in hist[t]:
                    for p in sheet:
                        mins[p.player_id] += (p.minutes_played or 0) / 90 / len(hist[t])
                        goals[p.player_id] += p.ga
                        pos[p.player_id] = p.position_group
                last = hist[t][-1]
                squad = {p.player_id for p in last if p.started or p.on_bench}
                start, total = {p.player_id for p in xi}, max(sum(goals.values()), 1)
                f["out_share"] = sum(v for p, v in mins.items() if p not in squad)
                f["out_goals"] = sum(v for p, v in goals.items() if p not in squad) / total
                f["sent_off"] = sum(bool(p.sent_off) for p in last)
                f["regulars"] = sum(mins[p] for p in start)
                f["missing_goals"] = sum(v for p, v in goals.items() if p not in start) / total
                f["missing_def"] = sum(v for p, v in mins.items() if p not in start and pos[p] == "defender")
                keepers = {p: v for p, v in mins.items() if pos[p] == "goalkeeper"}
                f["new_keeper"] = bool(keepers) and max(keepers, key=keepers.get) not in start
                f["changes"] = 11 - len(start & {p.player_id for p in last if p.started})
                f["xi_value"] = sum(value[p][0] / (value[p][1] + 20) for p in start)
            F[n, s] = [f[k] for k in NAMES]
        over = (df["FTHG"].iat[n] - df["FTAG"].iat[n]) - (xg[n, 0] - xg[n, 1])
        for s, t in enumerate(teams):
            sheet = sheets.get((mid[n], t), [])
            if sheet:
                hist[t].append(sheet)
            for p in sheet:
                if p.started and over == over:
                    value[p.player_id][0] += over * (1 - 2 * s)
                    value[p.player_id][1] += 1
    return df.index, mid, F


def load():
    """Top-five-league matches covered by the lineup data, with ratings and player features."""
    download()
    df = data.matches()
    xg = backtest.walk_forward(df[df["Div"].map(lambda d: d in COUNTRY_DIVS)].reset_index(drop=True),
                               pd.Timestamp("2020-08-01"))
    df = df[df["Div"].isin(COUNTRY_DIVS)].reset_index(drop=True)
    cups = pd.concat([_read(f, MATCHES) for f in CUPS])
    jobs = [(d, df[df["Div"] == d], xg[df["Div"] == d], cups) for d in FILES]
    mid, F = np.full(len(df), -1), np.full((len(df), 2, len(NAMES)), np.nan)
    with ProcessPoolExecutor() as pool:
        for idx, i, f in pool.map(_league, jobs):
            mid[idx], F[idx] = i, f
    top = df["Div"].isin(FILES).to_numpy() & (df["Date"] <= "2026-11-08").to_numpy()
    print("matches linked to lineup data:", {d: f"{(mid[top & (df.Div == d)] >= 0).mean():.1%}" for d in FILES})
    use = top & (mid >= 0)
    return df[use].reset_index(drop=True), xg[use], F[use]


COUNTRY_DIVS = {d for d, c in data.COUNTRY.items() if c in {data.COUNTRY[x] for x in FILES}}


def columns(F, groups):
    k = [NAMES.index(f) for g in groups for f in GROUPS[g]]
    return np.hstack([F[:, 0][:, k] - F[:, 1][:, k], F[:, 0][:, k] + F[:, 1][:, k]]) if k else np.zeros((len(F), 0))


def run():
    df, xg, F = load()
    probs, season = model.market_probs(xg), df["Season"].to_numpy()
    sets = [(), *[(g,) for g in GROUPS], tuple(GROUPS)]
    jobs, ys, odds = [], {}, {}
    for m in data.MARKETS:
        ys[m] = backtest.outcomes(df, m)
        odds[m] = {b: model.fair(data.odds(df, b, m)) for b in ("Avg", "AvgC")}
        for name, bases in [("without odds", [probs[m]]), ("early odds", [odds[m]["Avg"], probs[m]]),
                            ("closing odds", [odds[m]["AvgC"], probs[m]])]:
            jobs += [((m, name, g), season, bases, columns(F, g), ys[m]) for g in sets]
    with ProcessPoolExecutor() as pool:
        res = dict(pool.map(factors._job, jobs))
    print("Gain in log loss x1000 from adding the group (+/- 95%). Above zero helps.")
    for m in data.MARKETS:
        for name in ("without odds", "early odds", "closing odds"):
            base = res[m, name, ()]
            ok = np.isfinite(np.c_[base, odds[m]["Avg"], odds[m]["AvgC"]]).all(axis=1)
            sel, hold = ok & np.isin(season, factors.SELECT), ok & np.isin(season, factors.HOLD)
            print(f"\n== {m}, on top of: {name} ({sel.sum()} selection, {hold.sum()} holdout matches) ==")
            for g in sets[1:]:
                q = res[m, name, g]
                a, b = (factors._gain(1000 * (backtest.logloss(base[k], ys[m][k]) - backtest.logloss(q[k], ys[m][k])))
                        for k in (sel, hold))
                print(f"  {'ALL TOGETHER' if len(g) > 1 else g[0]:<24} selection {a[0]:+6.2f} +/- {a[1]:.2f}   "
                      f"holdout {b[0]:+6.2f} +/- {b[1]:.2f}{'   PASSES' if a[0] > a[1] else ''}")
            print(f"  holdout log loss: base {backtest.logloss(base[hold], ys[m][hold]).mean():.4f}, "
                  f"early odds {backtest.logloss(odds[m]['Avg'][hold], ys[m][hold]).mean():.4f}, "
                  f"closing odds {backtest.logloss(odds[m]['AvgC'][hold], ys[m][hold]).mean():.4f}")


if __name__ == "__main__":
    run()
