"""Match context: everything known about both teams before kickoff, apart from ratings and odds."""
from collections import defaultdict, deque

import numpy as np
import pandas as pd

# Each group is tested on its own in factors.py and used only if it improves predictions.
GROUPS = {
    "form": ["pts5", "gd5", "sotd5", "over_exp10"],
    "momentum (psychology)": ["win_streak", "winless_streak", "after_heavy_loss", "lead_lost10", "comeback10"],
    "fatigue": ["rest", "games14", "games30"],
    "table pressure": ["ppg", "rank", "gap_top", "gap_drop", "late_gap_top", "late_gap_drop"],
    "venue form": ["venue_over_exp"],
    "head-to-head": ["h2h_over_exp"],
    "style": ["shots10", "shots_against10", "corners10", "goals10", "conceded10"],
    "discipline": ["fouls10", "cards10", "reds10", "red_last"],
    "finishing luck": ["finish_luck10", "save_luck10"],
}
MATCH_GROUPS = {"referee": ["ref_goals", "ref_home"], "calendar": ["midweek", "progress", "evening"]}
TEAM = [f for g in GROUPS.values() for f in g]
MATCH = [f for g in MATCH_GROUPS.values() for f in g]


def _mean(rows, k, n):
    v = [r[k] for r in list(rows)[-n:] if r[k] == r[k]]
    return sum(v) / len(v) if v else np.nan


def _streak(rows, test):
    n = 0
    for r in reversed(rows):
        if not test(r):
            break
        n += 1
    return n


def _table(tab, team):
    """Points per game, rank (0 top, 1 bottom), and points gaps to first and to fourth from bottom."""
    pts, played = tab.get(team, (0, 0))
    if played < 4:
        return np.nan, np.nan, np.nan, np.nan
    order = sorted((v[0] for v in tab.values()), reverse=True)
    rank = sum(p > pts for p in order) / max(len(order) - 1, 1)
    return pts / played, rank, order[0] - pts, pts - order[-min(4, len(order))]


def build(df, xg):
    """Team features (n, 2, len(TEAM)) and match features (n, len(MATCH)) for date-sorted matches.

    Rows without a result (fixtures) get features but never feed into them. Results are added only
    after the whole day is processed, so no match sees a same-day result.
    """
    n = len(df)
    T, M = np.full((n, 2, len(TEAM)), np.nan), np.full((n, len(MATCH)), np.nan)
    hist = defaultdict(lambda: deque(maxlen=12))
    venue, h2h, refs = (defaultdict(lambda: deque(maxlen=k)) for k in (8, 6, 60))
    tables = defaultdict(dict)
    c = {k: df[k].to_numpy() for k in ("Div", "Season", "HomeTeam", "AwayTeam", "Referee", "Time")}
    num = {k: pd.to_numeric(df[k], errors="coerce").to_numpy(float) for k in
           ("FTHG", "FTAG", "HTHG", "HTAG", "HS", "AS", "HST", "AST", "HC", "AC", "HF", "AF", "HY", "AY", "HR", "AR")}
    day = df["Date"].to_numpy().astype("datetime64[D]").astype(int)
    dow = df["Date"].dt.dayofweek.to_numpy()
    size = df.groupby(["Div", "Season"])["HomeTeam"].transform("nunique").to_numpy()
    i = 0
    while i < n:
        j = i
        while j < n and day[j] == day[i]:
            j += 1
        for m in range(i, j):
            tab = tables[c["Div"][m], c["Season"][m]]
            h, a = c["HomeTeam"][m], c["AwayTeam"][m]
            games = (size[m] - 1) * 2
            prog = min((tab.get(h, (0, 0))[1] + tab.get(a, (0, 0))[1]) / 2 / max(games, 1), 1)
            for s, team in enumerate((h, a)):
                r = hist[team]
                if len(r) < 3:
                    continue
                last = r[-1]
                ppg, rank, top, drop = _table(tab, team)
                late = prog > 0.7
                T[m, s] = [
                    _mean(r, "pts", 5), _mean(r, "gd", 5), _mean(r, "sotd", 5), _mean(r, "over", 10),
                    _streak(r, lambda x: x["pts"] == 3), _streak(r, lambda x: x["pts"] < 3),
                    last["gd"] <= -3, _mean(r, "lead_lost", 10), _mean(r, "comeback", 10),
                    min(day[m] - last["day"], 14), sum(day[m] - x["day"] <= 14 for x in r),
                    sum(day[m] - x["day"] <= 30 for x in r),
                    ppg, rank, top, drop, top * late, drop * late,
                    _mean(venue[team, s], "over", 8),
                    _mean(h2h[frozenset((h, a))], team, 6),
                    _mean(r, "sh", 10), _mean(r, "sha", 10), _mean(r, "cor", 10), _mean(r, "gf", 10), _mean(r, "ga", 10),
                    _mean(r, "fouls", 10), _mean(r, "cards", 10), _mean(r, "red", 10), last["red"],
                    _mean(r, "fin", 10), _mean(r, "sav", 10)]
            ref = refs[c["Div"][m][:2], c["Referee"][m]] if isinstance(c["Referee"][m], str) else ()
            t = c["Time"][m]
            M[m] = [_mean(ref, "goals", 60) if len(ref) >= 15 else np.nan,
                    _mean(ref, "home", 60) if len(ref) >= 15 else np.nan,
                    dow[m] in (1, 2, 3), prog, isinstance(t, str) and t >= "18:00"]
        for m in range(i, j):
            v = {k: x[m] for k, x in num.items()}
            if v["FTHG"] != v["FTHG"]:
                continue
            h, a = c["HomeTeam"][m], c["AwayTeam"][m]
            tab = tables[c["Div"][m], c["Season"][m]]
            exp = xg[m, 0] - xg[m, 1]
            gd = v["FTHG"] - v["FTAG"]
            for s, (team, x, y, sg) in enumerate(((h, "H", "A", 1), (a, "A", "H", -1))):
                pts = 3 if gd * sg > 0 else int(gd == 0)
                ht = (v["HTHG"] - v["HTAG"]) * sg
                row = dict(pts=pts, gd=gd * sg, sotd=v[x + "ST"] - v[y + "ST"], over=(gd - exp) * sg, day=day[m],
                           lead_lost=float(ht > 0 and pts < 3), comeback=float(ht < 0 and pts > 0),
                           sh=v[x + "S"], sha=v[y + "S"], cor=v[x + "C"], gf=v[f"FT{x}G"], ga=v[f"FT{y}G"],
                           fouls=v[x + "F"], cards=v[x + "Y"] + 2 * v[x + "R"], red=v[x + "R"],
                           fin=v[f"FT{x}G"] - 0.31 * v[x + "ST"], sav=v[f"FT{y}G"] - 0.31 * v[y + "ST"])
                hist[team].append(row)
                venue[team, s].append(row)
                p = tab.get(team, (0, 0))
                tab[team] = (p[0] + pts, p[1] + 1)
            h2h[frozenset((h, a))].append({h: gd - exp, a: exp - gd})
            if isinstance(c["Referee"][m], str):
                refs[c["Div"][m][:2], c["Referee"][m]].append(
                    {"goals": v["FTHG"] + v["FTAG"] - xg[m].sum(), "home": gd - exp})
        i = j
    return T, M


def matrix(T, M, groups):
    """Design columns: home minus away, and home plus away, for each team feature."""
    out = []
    for g in groups:
        if g in GROUPS:
            k = [TEAM.index(f) for f in GROUPS[g]]
            out += [T[:, 0][:, k] - T[:, 1][:, k], T[:, 0][:, k] + T[:, 1][:, k]]
        else:
            out.append(M[:, [MATCH.index(f) for f in MATCH_GROUPS[g]]])
    return np.hstack(out) if out else np.zeros((len(T), 0))
