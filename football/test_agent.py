"""Run: python test_agent.py (needs downloaded data)."""
import leagues  # first: it limits numpy to one thread per process
import numpy as np
import pandas as pd

import agent
import backtest
import data
import model

p = model.fair(np.array([[2.0, 3.5, 4.0], [1.1, 9.0, 21.0]]))
assert np.allclose(p.sum(1), 1)
for q in model.market_probs(np.array([[1.5, 1.1], [0.4, 3.0]])).values():
    assert np.allclose(q.sum(1), 1) and (q > 0).all()

# Replay a past week, then corrupt every later result: predictions must not change.
df = data.matches()
t = pd.Timestamp("2026-11-06")
agent.EDGE = 0.0  # low enough to produce paper bets in one week
fx = df[(df.Date >= t) & (df.Date < t + pd.Timedelta(days=4))]
cards = agent.analyse(df, fx, t)
a = agent.to_log(cards, t)
bad = df.copy()
bad.loc[bad.Date >= t, agent.RESULT_COLS] = 9
assert agent.analyse(bad, fx, t) == cards  # covers every factor, not only the probabilities

s = agent.settle(a, df)
assert len(s) and s.Result.notna().all()
b = s[s.PaperBet.notna()]
assert len(b) > 5 and b.CLV.notna().all()
assert np.allclose(b.Profit, np.where(b.PaperBet == b.Result, b.Price - 1, -1))
# Spot-check factors against a direct lookup.
for c in cards[::9]:
    h = df[(df.Date < c["date"]) & ((df.HomeTeam == c["home"]) | (df.AwayTeam == c["home"]))].tail(5)
    gd = np.where(h.HomeTeam == c["home"], h.FTHG - h.FTAG, h.FTAG - h.FTHG)
    f = c["factors"]["form"]
    assert abs(f["Points per game, last 5"][0] - np.select([gd > 0, gd == 0], [3, 1]).mean()) < 0.01
    assert abs(f["Goal difference per game, last 5"][0] - gd.mean()) < 0.01

# Settled results agree with an independent lookup.
m = s[s.Market == "1X2"].merge(df.assign(Date=df.Date.dt.strftime("%Y-%m-%d")), on=["Date", "Div", "HomeTeam", "AwayTeam"])
want = np.select([m.FTHG > m.FTAG, m.FTHG == m.FTAG], ["Home", "Draw"], "Away")
assert (m.Result == want).all() and len(m) == (s.Market == "1X2").sum()
agent.report(s)
print("ok")

# Team names from two sources. The wrong fixture must not win.
import live
assert live._alike("Man United", "Manchester United") > 0.9 > live._alike("Arsenal", "Everton")
# Leagues without odds or shot data still get predictions, and no paper bets.
x = df[(df.Div == "BRA") & (df.Date >= "2026-11-20")].head(4)
c = agent.analyse(df, x, pd.Timestamp("2026-11-20"))
assert len(c) == 4 and all(k["markets"]["1X2"][0]["price"] is None for k in c) and agent.to_log(c, t).empty
print("ok: names and extra leagues")
