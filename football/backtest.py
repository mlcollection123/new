"""Walk-forward backtest. Every prediction uses only earlier matches."""
from concurrent.futures import ProcessPoolExecutor

import leagues  # first: it limits numpy to one thread per process
import numpy as np
import pandas as pd

import data
import model

HOLDOUT = "2425"  # settings were tuned on seasons before this one


def outcomes(df, market):
    gh, ga = df["FTHG"].to_numpy(), df["FTAG"].to_numpy()
    if market == "1X2":
        return np.where(gh > ga, 0, np.where(gh == ga, 1, 2))
    return np.where(gh + ga > 2.5, 0, 1)


def _country(job):
    c, start, days, kw = job
    xg = np.full((len(c), 2), np.nan)
    dates = c["Date"].to_numpy()
    for t in pd.date_range(start, c["Date"].max(), freq=f"{days}D"):
        m = (dates >= t.to_datetime64()) & (dates < (t + pd.Timedelta(days=days)).to_datetime64())
        if m.any():
            xg[m] = model.Ratings(c, t, **kw).expected_goals(c[m])
    return c.index, xg


def walk_forward(df, start, days=7, **kw):
    """Expected goals for each match, with ratings refitted every `days` days."""
    cols = ["Div", "Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "HST", "AST"]
    jobs = [(c[cols], start, days, kw) for _, c in df.groupby("Country")]
    xg = np.full((len(df), 2), np.nan)
    with ProcessPoolExecutor() as pool:
        for idx, part in pool.map(_country, jobs):
            xg[idx] = part
    return xg


def blended(df, pm, pq, y):
    """Blend weights for a season come from earlier seasons only."""
    out, weights = np.full(pm.shape, np.nan), {}
    s = df["Season"].to_numpy()
    for season in sorted(set(s))[2:]:
        b = model.Blend().fit(pm[s < season], pq[s < season], y[s < season])
        out[s == season] = b.predict(pm[s == season], pq[s == season])
        weights[season] = b.t
    return out, weights


def logloss(p, y):
    return -np.log(p[np.arange(len(y)), y])


def simulate(p, price, close, y, edge):
    """One-unit bets wherever p*price-1 > edge. Returns profit and closing-line value per bet."""
    ev = np.nan_to_num(p * price - 1, nan=-1)
    i, k = np.where(ev > edge)
    profit = np.where(y[i] == k, price[i, k] - 1, -1.0)
    return profit, price[i, k] * close[i, k] - 1, i


def line(name, prof, clv):
    if not len(prof):
        return f"  {name:<34} no bets"
    se = prof.std() / np.sqrt(len(prof))
    return (f"  {name:<34} bets {len(prof):>6}  ROI {prof.mean():+7.2%} "
            f"(95% CI {prof.mean() - 1.96 * se:+.1%} to {prof.mean() + 1.96 * se:+.1%})  "
            f"CLV {np.nanmean(clv):+.2%}")


def run():
    df = data.matches()
    xg = walk_forward(df, pd.Timestamp("2020-08-01"))
    stale = walk_forward(df, pd.Timestamp("2020-08-01"), days=28)
    probs, probs28 = model.market_probs(xg), model.market_probs(stale)
    hold = (df["Season"] >= HOLDOUT).to_numpy()
    print(f"Holdout: {hold.sum()} matches, {df.Date[hold].min().date()} to {df.Date[hold].max().date()}")
    final = {}
    for m in data.MARKETS:
        y = outcomes(df, m)
        price = {b: data.odds(df, b, m) for b in ("Avg", "Max", "B365", "AvgC")}
        pm, pc = model.fair(price["Avg"]), model.fair(price["AvgC"])
        p, w = blended(df, pm, probs[m], y)
        final[m] = p
        # The raw model is underconfident. Recalibrate it on earlier seasons, without odds.
        flat = np.full(pm.shape, 1 / pm.shape[1])
        q7, q28 = blended(df, flat, probs[m], y)[0], blended(df, flat, probs28[m], y)[0]
        ok = hold & np.isfinite(np.c_[pm, pc, p, q7, q28]).all(axis=1)
        print(f"\n== {m} ({ok.sum()} matches) ==")
        print("  log loss, lower is better / most likely outcome correct")
        base = np.bincount(y[~hold]) / (~hold).sum()
        for name, q in [("league base rate", np.tile(base, (len(df), 1))), ("our model, monthly refit", q28),
                        ("our model, weekly refit", q7), ("bookmaker average, pre-match", pm),
                        ("blend (bookmaker + model)", p), ("bookmaker average, closing", pc)]:
            print(f"  {name:<34} {logloss(q[ok], y[ok]).mean():.4f}   {(q[ok].argmax(1) == y[ok]).mean():.1%}")
        d = logloss(pm[ok], y[ok]) - logloss(p[ok], y[ok])
        print(f"  blend gain over bookmaker: {d.mean():+.5f} (+/- {1.96 * d.std() / np.sqrt(len(d)):.5f})")
        print("  blend weights market/model:", ", ".join(f"{s} {t[0]:.2f}/{t[1]:.2f}" for s, t in w.items()))
        for src, q in [("model alone", q7), ("blend", p)]:
            for book in ("B365", "Max"):
                for edge in (0.02, 0.05):
                    prof, clv, _ = simulate(q[ok], price[book][ok], pc[ok], y[ok], edge)
                    print(line(f"{src} @ {book}, edge>{edge:.0%}", prof, clv))
    y = outcomes(df, "1X2")
    q = blended(df, np.full(probs["1X2"].shape, 1 / 3), probs["1X2"], y)[0]
    close = model.fair(data.odds(df, "AvgC", "1X2"))
    ok = hold & df["Div"].isin(leagues.EXTRA).to_numpy() & np.isfinite(np.c_[q, close]).all(axis=1)
    print(f"\n== 1X2 in the {len(leagues.EXTRA)} extra leagues ({ok.sum()} matches, closing odds only) ==")
    for name, p in [("our model, weekly refit", q), ("bookmaker average, closing", close)]:
        print(f"  {name:<34} {logloss(p[ok], y[ok]).mean():.4f}   {(p[ok].argmax(1) == y[ok]).mean():.1%}")

    print("\n== Extra markets on the holdout: predicted average, actual rate, log loss against always guessing the rate ==")
    gh, ga = df["FTHG"].to_numpy(), df["FTAG"].to_numpy()
    actual = {"Both teams score": (gh > 0) & (ga > 0), "Over 1.5": gh + ga > 1, "Over 3.5": gh + ga > 3,
              "Home or draw": gh >= ga, "Away or draw": gh <= ga, "Home clean sheet": ga == 0, "Away clean sheet": gh == 0}
    for name, q in model.extra_markets(model.implied_goals(final["1X2"], final["OU2.5"])).items():
        ok = hold & np.isfinite(q)
        a, q = actual[name][ok], q[ok]
        r = a.mean()
        print(f"  {name:<18} {q.mean():.1%}  {r:.1%}   {-np.log(np.where(a, q, 1 - q)).mean():.4f} "
              f"against {-np.log(np.where(a, r, 1 - r)).mean():.4f}")


if __name__ == "__main__":
    run()
