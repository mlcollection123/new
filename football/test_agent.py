"""Run: python test_agent.py (needs downloaded data)."""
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
a = agent.predict(df, fx, t)
bad = df.copy()
bad.loc[bad.Date >= t, ["FTHG", "FTAG", "HST", "AST"]] = 9
pd.testing.assert_frame_equal(a, agent.predict(bad, fx, t))

s = agent.settle(a, df)
assert len(s) and s.Result.notna().all()
b = s[s.PaperBet.notna()]
assert len(b) > 5 and b.CLV.notna().all()
assert np.allclose(b.Profit, np.where(b.PaperBet == b.Result, b.Price - 1, -1))
# Settled results agree with an independent lookup.
m = s[s.Market == "1X2"].merge(df.assign(Date=df.Date.dt.strftime("%Y-%m-%d")), on=["Date", "Div", "HomeTeam", "AwayTeam"])
want = np.select([m.FTHG > m.FTAG, m.FTHG == m.FTAG], ["Home", "Draw"], "Away")
assert (m.Result == want).all() and len(m) == (s.Market == "1X2").sum()
agent.report(s)
print("ok")
