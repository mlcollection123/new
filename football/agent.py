"""Football prediction agent. Paper bets only: it never places a bet.

python agent.py run       refresh data, settle old predictions, predict upcoming matches
python agent.py report    scorecard by month
python agent.py backtest  rerun the historical test
python agent.py update    refresh data only
"""
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import backtest
import data
import model

LOG = Path(__file__).parent / "predictions.csv"
EDGE = 0.05  # flag a paper bet when probability * best price - 1 exceeds this
KEY = ["Date", "Div", "HomeTeam", "AwayTeam", "Market"]
NAMES = {"1X2": ["Home", "Draw", "Away"], "OU2.5": ["Over 2.5", "Under 2.5"]}


def blends(df):
    """Blend weights from every completed season since 2020-21 and the current one."""
    xg = backtest.walk_forward(df, pd.Timestamp("2020-08-01"))
    probs = model.market_probs(xg)
    return {m: model.Blend().fit(model.fair(data.odds(df, "Avg", m)), probs[m], backtest.outcomes(df, m))
            for m in data.MARKETS}


def predict(df, fx, now):
    """One row per fixture and market. Uses only results dated before `now`'s day."""
    day = pd.Timestamp(now).normalize()
    df = df[df["Date"] < day].reset_index(drop=True)
    fx = fx.reset_index(drop=True)
    weights = blends(df)
    xg = np.full((len(fx), 2), np.nan)
    for country, c in fx.groupby("Country"):
        xg[c.index] = model.Ratings(df[df["Country"] == country], day).expected_goals(c)
    probs, rows = model.market_probs(xg), []
    for m, names in NAMES.items():
        avg, best = data.odds(fx, "Avg", m), data.odds(fx, "Max", m)
        pm = model.fair(avg)
        p = weights[m].predict(pm, probs[m])
        for i, f in fx.iterrows():
            if not np.isfinite(np.r_[p[i], best[i]]).all():
                continue  # no odds, or a team with too little history
            top, ev = int(p[i].argmax()), p[i] * best[i] - 1
            k = int(ev.argmax())
            row = {"Date": f["Date"].date().isoformat(), "Div": f["Div"], "HomeTeam": f["HomeTeam"],
                   "AwayTeam": f["AwayTeam"], "Market": m, "Made": f"{now:%Y-%m-%d %H:%M}",
                   "Likely": names[top], "LikelyProb": round(p[i, top], 4), "FairOdds": round(1 / p[i, top], 2)}
            if ev[k] > EDGE:
                row |= {"PaperBet": names[k], "Price": best[i, k], "Edge": round(ev[k], 4)}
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


def show(new):
    for m in NAMES:
        t = new[new["Market"] == m].sort_values("LikelyProb", ascending=False)
        if len(t):
            print(f"\n{m}: 10 most confident of {len(t)}")
            print(t[["Date", "Div", "HomeTeam", "AwayTeam", "Likely", "LikelyProb", "FairOdds"]]
                  .head(10).to_string(index=False))
    b = new[new["PaperBet"].notna()].sort_values("Edge", ascending=False)
    print(f"\nPaper bets ({len(b)})")
    if len(b):
        print(b[["Date", "Div", "HomeTeam", "AwayTeam", "PaperBet", "Price", "Edge"]].to_string(index=False))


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
    new = predict(df, fx, now)
    if log is not None:  # the first prediction for a match stands
        old = set(map(tuple, log[KEY].astype(str).to_numpy()))
        new = new[[tuple(k) not in old for k in new[KEY].astype(str).to_numpy()]]
    log = new if log is None else (pd.concat([log, new], ignore_index=True) if len(new) else log)
    log.to_csv(LOG, index=False)
    print(f"{len(new)} new predictions logged to {LOG.name}")
    show(new)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) == 2 else ""
    if cmd == "run":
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
