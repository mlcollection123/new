"""Test every group of factors: does it improve predictions on matches it has not seen?

A group is admitted only if its gain on the selection seasons is clearly above zero.
The holdout seasons then check the result and play no part in the choice.
"""
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import leagues  # first: it limits numpy to one thread per process
import numpy as np
import pandas as pd
from scipy.optimize import minimize

import backtest
import context
import data
import model

SELECT, HOLD = ["2223", "2324"], ["2425", "2526", "2627"]
ADMITTED = Path(__file__).parent / "admitted.json"
RIDGE = 300.0


class Logit:
    """Outcome probabilities from odds and/or ratings (log scale) plus context factors."""

    def fit(self, bases, X, y):
        ok = np.isfinite(np.hstack(bases)).all(axis=1)
        B, X, y = np.stack([np.log(b[ok]) for b in bases]), X[ok], y[ok]
        self.mu = np.nan_to_num(np.nanmean(X, axis=0)) if X.shape[1] else np.zeros(0)
        self.sd = np.nan_to_num(np.nanstd(X, axis=0)) + 1e-9 if X.shape[1] else np.ones(0)
        Z, K, n = self._z(X), B.shape[2], len(y)
        Y = np.eye(K)[y]
        k0 = len(bases)

        def f(t):
            P = self._p(t, B, Z)
            C = t[k0:].reshape(-1, K)
            E = P - Y
            g = Z.T @ E
            g[1:] += RIDGE * C[1:]
            loss = -np.log((P * Y).sum(1)).sum() + RIDGE / 2 * (C[1:] ** 2).sum()
            return loss / n, np.r_[(B * E).sum(axis=(1, 2)), g.ravel()] / n
        t0 = np.zeros(k0 + Z.shape[1] * K)
        t0[0] = 1
        self.t = minimize(f, t0, jac=True, method="L-BFGS-B", options={"maxiter": 500}).x
        return self

    def _z(self, X):  # a missing value counts as average
        return np.c_[np.ones(len(X)), np.clip(np.nan_to_num((X - self.mu) / self.sd), -4, 4)]

    @staticmethod
    def _p(t, B, Z):
        k0 = len(B)
        z = np.tensordot(t[:k0], B, 1) + Z @ t[k0:].reshape(-1, B.shape[2])
        z = np.exp(z - z.max(axis=1, keepdims=True))
        return z / z.sum(axis=1, keepdims=True)

    def predict(self, bases, X):
        return self._p(self.t, np.stack([np.log(b) for b in bases]), self._z(X))


def prepare(df):
    xg = backtest.walk_forward(df, pd.Timestamp("2020-08-01"))
    return xg, *context.build(df, xg)


def forward(season, bases, X, y):
    out = np.full(bases[0].shape, np.nan)
    for s in SELECT + HOLD:
        te = season == s
        out[te] = Logit().fit([b[season < s] for b in bases], X[season < s], y[season < s]).predict(
            [b[te] for b in bases], X[te])
    return out


def _job(a):
    return a[0], forward(*a[1:])


def _gain(d):
    return d.mean(), 1.96 * d.std() / np.sqrt(len(d))


def run():
    df = data.matches()
    xg, T, M = prepare(df)
    probs, season = model.market_probs(xg), df["Season"].to_numpy()
    groups = [*context.GROUPS, *context.MATCH_GROUPS]
    admitted, jobs, info = {}, [], {}
    for m in data.MARKETS:
        y, pm = backtest.outcomes(df, m), model.fair(data.odds(df, "Avg", m))
        info[m] = y, pm
        for odds_used in (False, True):
            bases = [pm, probs[m]] if odds_used else [probs[m]]
            for g in [(), *[(g,) for g in groups], tuple(groups)]:
                jobs.append(((m, odds_used, g), season, bases, context.matrix(T, M, g), y))
    with ProcessPoolExecutor() as pool:
        res = dict(pool.map(_job, jobs))
    print("Gain in log loss x1000 over the same model without the factor (+/- 95%). Above zero helps.")
    for m, (y, pm) in info.items():
        for odds_used in (False, True):
            base = res[m, odds_used, ()]
            ok = np.isfinite(np.c_[base, pm]).all(axis=1)
            sel, hold = ok & np.isin(season, SELECT), ok & np.isin(season, HOLD)
            print(f"\n== {m}, {'on top of bookmaker odds' if odds_used else 'without odds'} "
                  f"({sel.sum()} selection, {hold.sum()} holdout matches) ==")
            keep = []
            for g in [*[(g,) for g in groups], tuple(groups)]:
                q = res[m, odds_used, g]
                a, b = (_gain(1000 * (backtest.logloss(base[k], y[k]) - backtest.logloss(q[k], y[k]))) for k in (sel, hold))
                good = len(g) == 1 and a[0] > a[1]
                keep += g if good else ()
                print(f"  {'ALL TOGETHER' if len(g) > 1 else g[0]:<24} selection {a[0]:+6.2f} +/- {a[1]:.2f}   "
                      f"holdout {b[0]:+6.2f} +/- {b[1]:.2f}{'   ADMITTED' if good else ''}")
            print(f"  holdout log loss: base {backtest.logloss(base[hold], y[hold]).mean():.4f}, "
                  f"bookmaker {backtest.logloss(pm[hold], y[hold]).mean():.4f}")
            admitted.setdefault(m, {})["with odds" if odds_used else "stats only"] = keep
    ADMITTED.write_text(json.dumps(admitted, indent=1) + "\n")
    print("\nAdmitted:", json.dumps(admitted, indent=1))


if __name__ == "__main__":
    run()
