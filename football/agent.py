"""Football prediction agent. Paper bets only: it never places a bet.

python agent.py run       refresh data, settle old predictions, predict upcoming matches
python agent.py show      filter the latest predictions (--help lists the filters)
python agent.py factors   retest every factor group and update which ones are used
python agent.py report    scorecard by month
python agent.py backtest  rerun the historical test
python agent.py update    refresh data only
"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import backtest
import context
import data
import factors
import model

HERE = Path(__file__).parent
LOG, CARDS, PAGE = HERE / "predictions.csv", data.DATA / "upcoming.json", HERE / "report.html"
EDGE = 0.05  # flag a paper bet when probability * best price - 1 exceeds this
KEY = ["Date", "Div", "HomeTeam", "AwayTeam", "Market"]
RESULT_COLS = ["FTHG", "FTAG", "HTHG", "HTAG", "HS", "AS", "HST", "AST", "HC", "AC", "HF", "AF", "HY", "AY", "HR", "AR"]
LEAGUES = {"E0": "England Premier League", "E1": "England Championship", "E2": "England League One",
           "E3": "England League Two", "SC0": "Scotland Premiership", "D1": "Germany Bundesliga",
           "D2": "Germany 2. Bundesliga", "I1": "Italy Serie A", "I2": "Italy Serie B", "SP1": "Spain La Liga",
           "SP2": "Spain Segunda", "F1": "France Ligue 1", "F2": "France Ligue 2", "N1": "Netherlands Eredivisie",
           "B1": "Belgium Pro League", "P1": "Portugal Primeira Liga", "T1": "Turkey Super Lig",
           "G1": "Greece Super League"}
LABELS = {
    "pts5": "Points per game, last 5", "gd5": "Goal difference per game, last 5",
    "sotd5": "Shots on target difference, last 5", "over_exp10": "Goals above expectation, last 10",
    "win_streak": "Wins in a row", "winless_streak": "Games without a win", "after_heavy_loss": "Lost last match by 3+",
    "lead_lost10": "Half-time leads not won, last 10", "comeback10": "Comebacks from behind at half-time, last 10",
    "rest": "Days since last league match (max 14)", "games14": "League matches in 14 days",
    "games30": "League matches in 30 days", "ppg": "Points per game, season", "rank": "Table position (0 top, 1 bottom)",
    "gap_top": "Points behind first", "gap_drop": "Points above 4th from bottom",
    "late_gap_top": "Points behind first, late season", "late_gap_drop": "Points above 4th from bottom, late season",
    "venue_over_exp": "Goals above expectation at this venue type", "h2h_over_exp": "Goals above expectation in this fixture",
    "shots10": "Shots per game", "shots_against10": "Shots conceded per game", "corners10": "Corners per game",
    "goals10": "Goals per game", "conceded10": "Goals conceded per game", "fouls10": "Fouls per game",
    "cards10": "Card points per game", "reds10": "Red cards per game", "red_last": "Red cards in last match",
    "finish_luck10": "Finishing above average", "save_luck10": "Conceding above average",
    "ref_goals": "Referee: goals above expectation", "ref_home": "Referee: home lean in goals",
    "midweek": "Midweek", "progress": "Season played", "evening": "Evening kickoff"}
NAMES = {"1X2": ["Home", "Draw", "Away"], "OU2.5": ["Over 2.5", "Under 2.5"]}


def _final(groups, pm, pq, X, y, pm2, pq2, X2):
    """Final probabilities: odds and ratings, plus any factor group that passed factors.py."""
    if groups:
        return factors.Logit().fit([pm, pq], X, y).predict([pm2, pq2], X2)
    return model.Blend().fit(pm, pq, y).predict(pm2, pq2)


def analyse(df, fx, now):
    """One card per fixture with everything the agent knows. Uses only results before `now`'s day."""
    day = pd.Timestamp(now).normalize()
    df, n = df[df["Date"] < day].reset_index(drop=True), len(fx)
    fx = fx.sort_values("Date", kind="stable", ignore_index=True).assign(
        Season=df["Season"].iloc[-1], **{k: np.nan for k in RESULT_COLS})
    xg = np.full((n, 2), np.nan)
    for country, c in fx.groupby("Country"):
        xg[c.index] = model.Ratings(df[df["Country"] == country], day).expected_goals(c)
    both = pd.concat([df, fx.reindex(columns=df.columns)], ignore_index=True)
    past_xg = backtest.walk_forward(df, pd.Timestamp("2020-08-01"))
    T, M = context.build(both, np.r_[past_xg, xg])
    probs, past = model.market_probs(xg), model.market_probs(past_xg)
    admitted = json.loads(factors.ADMITTED.read_text())
    final, stats, best = {}, {}, {}
    for m in NAMES:
        y, rules = backtest.outcomes(df, m), admitted[m]
        X = context.matrix(T, M, rules["with odds"])
        final[m] = _final(rules["with odds"], model.fair(data.odds(df, "Avg", m)), past[m], X[:-n], y,
                          model.fair(data.odds(fx, "Avg", m)), probs[m], X[-n:])
        X = context.matrix(T, M, rules["stats only"])
        stats[m] = factors.Logit().fit([past[m]], X[:-n], y).predict([probs[m]], X[-n:])
        best[m] = data.odds(fx, "Max", m)
    goals = model.implied_goals(final["1X2"], final["OU2.5"])
    extra, grid = model.extra_markets(goals), model.score_grid(goals)
    T, M, cards = T[-n:], M[-n:], []
    for i, f in fx.iterrows():
        mk = {m: [{"pick": name, "prob": round(final[m][i, k], 4), "stats": round(stats[m][i, k], 4),
                   "price": best[m][i, k], "edge": round(final[m][i, k] * best[m][i, k] - 1, 4)}
                  for k, name in enumerate(names)]
              for m, names in NAMES.items() if np.isfinite(np.r_[final[m][i], best[m][i]]).all()}
        if not mk:
            continue  # no odds, or a team with too little history
        full = len(mk) == len(NAMES)
        top = np.argsort(-grid[i].ravel())[:3] if full else []
        cards.append({
            "date": f["Date"].date().isoformat(), "time": f["Time"] if isinstance(f.get("Time"), str) else "",
            "div": f["Div"], "league": LEAGUES[f["Div"]], "home": f["HomeTeam"], "away": f["AwayTeam"], "markets": mk,
            "goals": goals[i].round(2).tolist() if full else None,
            "extra": {k: round(v[i], 4) for k, v in extra.items()} if full else {},
            "scores": [[f"{s // model.GRID}-{s % model.GRID}", round(grid[i].ravel()[s], 4)] for s in top],
            "factors": {g: {LABELS[k]: [_num(T[i, s, context.TEAM.index(k)]) for s in (0, 1)] for k in ks}
                        for g, ks in context.GROUPS.items()},
            "match": {LABELS[k]: _num(M[i, j]) for j, k in enumerate(context.MATCH)}})
    return cards


def _num(x):
    return None if x != x else round(float(x), 2)


def to_log(cards, now):
    """One log row per fixture and market."""
    rows = []
    for c in cards:
        for m, picks in c["markets"].items():
            top, bet = max(picks, key=lambda x: x["prob"]), max(picks, key=lambda x: x["edge"])
            row = {"Date": c["date"], "Div": c["div"], "HomeTeam": c["home"], "AwayTeam": c["away"], "Market": m,
                   "Made": f"{now:%Y-%m-%d %H:%M}", "Likely": top["pick"], "LikelyProb": top["prob"],
                   "FairOdds": round(1 / top["prob"], 2)}
            if bet["edge"] > EDGE:
                row |= {"PaperBet": bet["pick"], "Price": bet["price"], "Edge": bet["edge"]}
            rows.append(row)
    return pd.DataFrame(rows, columns=KEY + ["Made", "Likely", "LikelyProb", "FairOdds", "PaperBet", "Price",
                                             "Edge", "Result", "Profit", "CLV"])


def load_log():
    if not LOG.exists():
        return None
    return pd.read_csv(LOG, dtype={"PaperBet": object, "Result": object})


def settle(log, df):
    """Fill in result, paper profit and closing-line value. Allows a fixture to move by 3 days."""
    idx = {}
    for i, k in enumerate(zip(df["Div"], df["HomeTeam"], df["AwayTeam"])):
        idx.setdefault(k, []).append(i)
    res = {m: backtest.outcomes(df, m) for m in NAMES}
    close = {m: model.fair(data.odds(df, "AvgC", m)) for m in NAMES}
    log = log.astype({"Result": object, "PaperBet": object, "Profit": float, "CLV": float})
    for n, r in log[log["Result"].isna()].iterrows():
        hit = [i for i in idx.get((r["Div"], r["HomeTeam"], r["AwayTeam"]), [])
               if abs((df["Date"][i] - pd.Timestamp(r["Date"])).days) <= 3]
        if not hit:
            continue
        i, names = hit[0], NAMES[r["Market"]]
        log.loc[n, "Result"] = names[res[r["Market"]][i]]
        if isinstance(r["PaperBet"], str):
            k = names.index(r["PaperBet"])
            log.loc[n, "Profit"] = r["Price"] - 1 if log.loc[n, "Result"] == r["PaperBet"] else -1.0
            log.loc[n, "CLV"] = r["Price"] * close[r["Market"]][i, k] - 1
    return log


def report(log):
    done = log[log["Result"].notna()]
    if done.empty:
        print("No settled predictions yet.")
        return
    print("month    predictions  correct  expected  paper bets  profit (units)     ROI     CLV")
    for month, g in [*done.groupby(done["Date"].str[:7]), ("total", done)]:
        b = g[g["PaperBet"].notna()]
        bets = f"{b.Profit.sum():>+14.2f} {b.Profit.mean():>+8.1%} {b.CLV.mean():>+7.1%}" if len(b) else ""
        print(f"{month:<8} {len(g):>11} {(g.Likely == g.Result).mean():>8.1%} {g.LikelyProb.mean():>9.1%} "
              f"{len(b):>11} {bets}")
    print("CLV is the bet price against the closing price. Steady positive CLV is the first sign of a real edge.")


def show(argv):
    p = argparse.ArgumentParser(prog="agent.py show", description="Filter the latest predictions.")
    p.add_argument("--league", nargs="+", help="division codes, for example E0 SP1")
    p.add_argument("--team", help="part of a team name")
    p.add_argument("--market", choices=list(NAMES))
    p.add_argument("--pick", help="for example Home, Draw, 'Over 2.5'")
    p.add_argument("--date-from", help="YYYY-MM-DD")
    p.add_argument("--date-to", help="YYYY-MM-DD")
    for k in ("prob", "price", "edge"):
        p.add_argument(f"--min-{k}", type=float)
        p.add_argument(f"--max-{k}", type=float)
    p.add_argument("--stats-agree", action="store_true", help="only picks the stats-only model also rates most likely")
    p.add_argument("--all-picks", action="store_true", help="every outcome, not only the most likely one")
    p.add_argument("--sort", choices=["prob", "price", "edge", "date"], default="prob")
    p.add_argument("--limit", type=int, default=30)
    a = p.parse_args(argv)
    if not CARDS.exists():
        raise SystemExit("Nothing to show yet. Run: python agent.py run")
    rows = []
    for c in json.loads(CARDS.read_text())["cards"]:
        for m, picks in c["markets"].items():
            top, st = (max(picks, key=lambda x: x[k])["pick"] for k in ("prob", "stats"))
            for x in picks:
                wanted = a.all_picks or a.pick or x["pick"] == top
                if (wanted and (not a.league or c["div"] in a.league) and a.market in (None, m)
                        and (not a.team or a.team.lower() in f"{c['home']}|{c['away']}".lower())
                        and (not a.pick or x["pick"].lower() == a.pick.lower())
                        and (a.date_from or "") <= c["date"] <= (a.date_to or "9")
                        and (not a.stats_agree or x["pick"] == st)
                        and all((getattr(a, f"min_{k}") is None or x[k] >= getattr(a, f"min_{k}"))
                                and (getattr(a, f"max_{k}") is None or x[k] <= getattr(a, f"max_{k}"))
                                for k in ("prob", "price", "edge"))):
                    rows.append({"date": c["date"], "div": c["div"], "home": c["home"], "away": c["away"], **x})
    if not rows:
        print("No match passes these filters.")
        return
    t = pd.DataFrame(rows).sort_values(a.sort, ascending=a.sort == "date", kind="stable")
    print(t.head(a.limit).to_string(index=False))
    print(f"{min(a.limit, len(t))} of {len(t)} shown")


def write_page(cards, now):
    payload = {"made": f"{now:%Y-%m-%d %H:%M}", "edge": EDGE, "cards": cards,
               "used": json.loads(factors.ADMITTED.read_text())}
    text = json.dumps(payload, allow_nan=False)
    CARDS.write_text(text)
    PAGE.write_text((HERE / "page.html").read_text().replace("__DATA__", text.replace("<", "\\u003c")))


def run():
    failed = data.update()
    df, log = data.matches(), load_log()
    if log is not None:
        log = settle(log, df)
        log.to_csv(LOG, index=False)
    if "fixtures.csv" in failed:
        raise SystemExit("Fixtures were not refreshed, so no new predictions were made.")
    now = datetime.now(ZoneInfo("Europe/London")).replace(tzinfo=None)  # kickoff times are UK time
    fx = data.fixtures()
    kickoff = fx["Date"] + pd.to_timedelta(fx["Time"].fillna("00:00") + ":00")
    fx = fx[kickoff > now]
    if fx.empty:
        print("No upcoming fixtures with odds. They are usually published a few days ahead.")
        return
    cards = analyse(df, fx, now)
    write_page(cards, now)
    new = to_log(cards, now)
    if log is not None:  # the first prediction for a match stands
        old = set(map(tuple, log[KEY].astype(str).to_numpy()))
        new = new[[tuple(k) not in old for k in new[KEY].astype(str).to_numpy()]]
    log = new if log is None else (pd.concat([log, new], ignore_index=True) if len(new) else log)
    log.to_csv(LOG, index=False)
    print(f"{len(cards)} matches analysed, {len(new)} new predictions logged to {LOG.name}, "
          f"{new['PaperBet'].notna().sum()} paper bets")
    print(f"Open {PAGE.name} to browse and filter, or use: python agent.py show --help")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) == 2 or sys.argv[1:2] == ["show"] else ""
    if cmd == "show":
        show(sys.argv[2:])
    elif cmd == "factors":
        factors.run()
    elif cmd == "run":
        run()
    elif cmd == "report":
        log = load_log()
        print("Nothing logged yet. Run: python agent.py run") if log is None else report(log)
    elif cmd == "backtest":
        backtest.run()
    elif cmd == "update":
        sys.exit(bool(data.update()))
    else:
        sys.exit(__doc__)
