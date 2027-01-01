"""Goal model: time-decayed Poisson attack/defence ratings, per country."""
import numpy as np
from scipy import sparse
from scipy.optimize import minimize
from scipy.spatial import cKDTree
from scipy.stats import poisson

HALF_LIFE = 250.0   # days
RIDGE = 2.0         # shrinkage of team ratings, in goals
SHOT_WEIGHT = 0.6   # share of the rating signal from shots on target, not goals
RHO = -0.05         # Dixon-Coles low-score correction
GRID = 11


class Ratings:
    """Fit on matches strictly before `asof`. Divisions of one country share ratings."""

    def __init__(self, df, asof, half_life=HALF_LIFE, ridge=RIDGE, shot_weight=SHOT_WEIGHT):
        df = df[(df["Date"] < asof) & (df["Date"] >= asof - np.timedelta64(int(4 * half_life), "D"))]
        self.teams = {t: i for i, t in enumerate(sorted(set(df["HomeTeam"]) | set(df["AwayTeam"])))}
        self.divs = {d: i for i, d in enumerate(sorted(set(df["Div"])))}
        n, T, D = len(df), len(self.teams), len(self.divs)
        h, a = df["HomeTeam"].map(self.teams).to_numpy(), df["AwayTeam"].map(self.teams).to_numpy()
        d = df["Div"].map(self.divs).to_numpy()
        w = 0.5 ** ((asof - df["Date"]).dt.days.to_numpy() / half_life)
        goals = df[["FTHG", "FTAG"]].to_numpy(float)
        sot = df[["HST", "AST"]].to_numpy(float)
        ok = np.isfinite(sot).all(axis=1)
        conv = (w[ok, None] * goals[ok]).sum() / max((w[ok, None] * sot[ok]).sum(), 1e-9)
        y = np.where(ok[:, None], (1 - shot_weight) * goals + shot_weight * conv * np.nan_to_num(sot), goals)
        y, w = np.r_[y[:, 0], y[:, 1]], np.r_[w, w]
        # columns: division level, division home advantage, attack, defence
        r = np.arange(n)
        rows = np.r_[r, r, r, r, r + n, r + n, r + n]
        cols = np.r_[d, D + d, 2 * D + h, 2 * D + T + a, d, 2 * D + a, 2 * D + T + h]
        X = sparse.csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(2 * n, 2 * D + 2 * T))
        pen = np.r_[np.full(2 * D, 1e-3), np.full(2 * T, ridge)]
        b = np.zeros(X.shape[1])
        b[:D] = np.log(np.average(y, weights=w))
        for _ in range(25):  # Newton steps for a ridge-penalised Poisson regression
            mu = np.exp(X @ b)
            grad = X.T @ (w * (y - mu)) - np.r_[np.zeros(2 * D), pen[2 * D:] * b[2 * D:]]
            step = np.linalg.solve((X.T @ X.multiply((w * mu)[:, None])).toarray() + np.diag(pen), grad)
            b += step
            if np.abs(step).max() < 1e-5:
                break
        self.level, self.home = b[:D], b[D:2 * D]
        self.att, self.dfn = b[2 * D:2 * D + T], b[2 * D + T:]
        self.seen = np.bincount(np.r_[h, a], minlength=T)

    def expected_goals(self, df):
        """NaN for a team with fewer than 5 matches on record."""
        out = np.full((len(df), 2), np.nan)
        for i, (d, h, a) in enumerate(zip(df["Div"], df["HomeTeam"], df["AwayTeam"])):
            h, a, d = self.teams.get(h), self.teams.get(a), self.divs.get(d)
            if None in (h, a, d) or min(self.seen[h], self.seen[a]) < 5:
                continue
            out[i] = (np.exp(self.level[d] + self.home[d] + self.att[h] + self.dfn[a]),
                      np.exp(self.level[d] + self.att[a] + self.dfn[h]))
        return out


def score_grid(xg):
    """Probability of every score up to 10-10."""
    k = np.arange(GRID)
    g = poisson.pmf(k, xg[:, :1])[:, :, None] * poisson.pmf(k, xg[:, 1:])[:, None, :]
    lh, la = xg[:, 0], xg[:, 1]
    g[:, 0, 0] *= 1 - lh * la * RHO
    g[:, 0, 1] *= 1 + lh * RHO
    g[:, 1, 0] *= 1 + la * RHO
    g[:, 1, 1] *= 1 - RHO
    return g / g.sum(axis=(1, 2), keepdims=True)


def market_probs(xg):
    """Expected goals -> {market: probabilities}."""
    g = score_grid(xg)
    i, j = np.indices((GRID, GRID))
    def s(mask):
        return g[:, mask].sum(axis=1)
    return {"1X2": np.c_[s(i > j), s(i == j), s(i < j)], "OU2.5": np.c_[s(i + j > 2), s(i + j < 3)]}


def extra_markets(xg):
    g = score_grid(xg)
    i, j = np.indices((GRID, GRID))
    return {"Both teams score": g[:, (i > 0) & (j > 0)].sum(1), "Over 1.5": g[:, i + j > 1].sum(1),
            "Over 3.5": g[:, i + j > 3].sum(1), "Home or draw": g[:, i >= j].sum(1),
            "Away or draw": g[:, i <= j].sum(1), "Home clean sheet": g[:, j == 0].sum(1),
            "Away clean sheet": g[:, i == 0].sum(1)}


def implied_goals(p1x2, pou):
    """Expected goals that best reproduce the final 1X2 and over/under probabilities."""
    k = np.arange(0.1, 5.0, 0.04)
    grid = np.array(np.meshgrid(k, k)).reshape(2, -1).T
    q = market_probs(grid)
    want = np.c_[p1x2, pou[:, :1]]
    out, ok = np.full((len(want), 2), np.nan), np.isfinite(want).all(axis=1)
    out[ok] = grid[cKDTree(np.c_[q["1X2"], q["OU2.5"][:, :1]]).query(want[ok])[1]]
    return out


def fair(o):
    """Remove the bookmaker margin (power method, which handles longshot bias)."""
    lo, hi = np.full(len(o), 0.5), np.full(len(o), 3.0)
    for _ in range(50):
        mid = (lo + hi) / 2
        over = np.nansum((1 / o) ** mid[:, None], axis=1) > 1
        lo, hi = np.where(over, mid, lo), np.where(over, hi, mid)
    p = (1 / o) ** lo[:, None]
    return p / p.sum(axis=1, keepdims=True)


class Blend:
    """log p = a*log(market) + b*log(model) + outcome bias. b is what the model adds."""

    def fit(self, pm, pq, y):
        ok = np.isfinite(pm).all(axis=1) & np.isfinite(pq).all(axis=1)
        pm, pq, y = pm[ok], pq[ok], y[ok]
        r = np.arange(len(y))

        def nll(t):
            return -np.log(self._p(t, pm, pq)[r, y]).mean()
        self.t = minimize(nll, np.r_[0.9, 0.1, np.zeros(pm.shape[1] - 1)], method="BFGS").x
        return self

    @staticmethod
    def _p(t, pm, pq):
        z = t[0] * np.log(pm) + t[1] * np.log(pq) + np.r_[0.0, t[2:]]
        z = np.exp(z - z.max(axis=1, keepdims=True))
        return z / z.sum(axis=1, keepdims=True)

    def predict(self, pm, pq):
        return self._p(self.t, pm, pq)
