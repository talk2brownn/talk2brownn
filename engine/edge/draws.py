"""Draw model: the market's draw price plus a learned correction.

What the research says, and how it shapes this model:
  - Bookmakers' draw prices carry a weaker favourite-longshot bias than their
    longshot win prices (Hegarty & Whelan), so the market's draw probability
    is the right starting point.
  - The simple multiplicative margin removal matches observed draw counts,
    while longshot-bias corrections (power, Shin) underestimate draws
    (arXiv 2604.17194), so draws use multiplicative margin removal.
  - Poisson goal models produce too few draws (Karlis & Ntzoufras add extra
    mass on level scores), and evenly matched, low-scoring games draw more.

The correction is a logistic regression trained on football-data.co.uk
results since 2019/20. Inputs are known before kick-off:
  1. the market's draw probability (as log-odds),
  2. how evenly matched the teams are (|home - away| win probability),
  3. the market's chance of Over 2.5 goals,
  4. the league's draw rate in earlier seasons,
  5. each team's recent draw rate (last 20 games, shrunk toward the league).
It is retrained from scratch on every run and tested on the latest seasons it
did not see, so the site can show honestly whether it beats the market.
"""

from __future__ import annotations

import math
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import date

import numpy as np
from scipy.optimize import minimize

from .data.footballdata import DIVISIONS, MatchRow, load_fixtures, load_season, previous_seasons
from .odds import fair_probabilities

TRAIN_SEASONS = 8          # current season plus seven before it (Avg odds start in 2019/20)
TEAM_WINDOW = 20           # recent games used for a team's draw rate
SHRINK = 10.0              # pseudo-games pulling a team's rate toward its league
FEATURES = ["market_logit", "closeness", "p_over", "league_rate", "team_rate"]


@dataclass
class DrawRow:
    match_id: str
    div: str
    season: str
    day: date
    home: str
    away: str
    p_market: float
    feats: list[float]
    drew: int | None = None          # None for fixtures not yet played
    odds_pre: float | None = None    # average pre-match draw price
    odds_close: float | None = None  # Pinnacle closing draw price, if any


@dataclass
class DrawModel:
    weights: np.ndarray
    mean: np.ndarray
    scale: np.ndarray
    report: dict = field(default_factory=dict)

    def predict(self, feats: list[float]) -> float:
        x = (np.asarray(feats) - self.mean) / self.scale
        z = self.weights[0] + x @ self.weights[1:]
        return float(1 / (1 + math.exp(-z)))


# ------------------------------------------------------------ features

def _market(row: MatchRow) -> tuple[float, float, float] | None:
    x = [row.num(k) for k in ("AvgH", "AvgD", "AvgA")]
    o, u = row.num("Avg>2.5"), row.num("Avg<2.5")
    if not all(v and v > 1 for v in x) or not (o and u and o > 1 and u > 1):
        return None
    if not -0.02 <= sum(1 / v for v in x) - 1 <= 0.20:
        return None
    ph, pd, pa = fair_probabilities(x, "multiplicative")
    return pd, abs(ph - pa), fair_probabilities([o, u], "multiplicative")[0]


class _History:
    """Running draw counts, so every feature uses only earlier matches."""

    def __init__(self):
        self.team: dict[tuple[str, str], deque] = defaultdict(lambda: deque(maxlen=TEAM_WINDOW))
        self.league_season: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])

    def league_rate(self, div: str, season: str, seasons: list[str]) -> float:
        draws = games = 0
        for s in seasons:
            if s >= season:
                continue
            d, g = self.league_season[(div, s)]
            draws, games = draws + d, games + g
        return (draws + 0.26 * 50) / (games + 50)   # 26% is a typical European draw rate

    def team_rate(self, div: str, team: str, league: float) -> float:
        h = self.team[(div, team)]
        return (sum(h) + SHRINK * league) / (len(h) + SHRINK)

    def add(self, div: str, season: str, home: str, away: str, drew: int) -> None:
        self.team[(div, home)].append(drew)
        self.team[(div, away)].append(drew)
        tally = self.league_season[(div, season)]
        tally[0] += drew
        tally[1] += 1


def _features(row: MatchRow, season: str, hist: _History, seasons: list[str]) -> DrawRow | None:
    m = _market(row)
    if m is None:
        return None
    pd, closeness, p_over = m
    league = hist.league_rate(row.div, season, seasons)
    team = (hist.team_rate(row.div, row.home, league) + hist.team_rate(row.div, row.away, league)) / 2
    feats = [math.log(pd / (1 - pd)), closeness, p_over, league, team]
    return DrawRow(row.match_id, row.div, season, row.date, row.home, row.away, pd, feats,
                   odds_pre=row.num("AvgD"), odds_close=row.num("PSCD") or row.num("AvgCD"))


def build_dataset(today: date, divisions: list[str] | None = None) -> tuple[list[DrawRow], _History, list[str]]:
    """Every finished match since 2019/20 with pre-match features, in date order."""
    seasons = sorted(previous_seasons(today, TRAIN_SEASONS))
    divisions = divisions or list(DIVISIONS)
    matches: list[tuple[str, MatchRow]] = []
    for s in seasons:
        for div in divisions:
            matches += [(s, r) for r in load_season(div, s, max_age_hours=12.0 if s == seasons[-1] else 24 * 30)]
    matches.sort(key=lambda x: x[1].date)
    hist = _History()
    rows = []
    for season, r in matches:
        hg, ag = r.num("FTHG"), r.num("FTAG")
        if hg is None or ag is None:
            continue
        drew = int(hg == ag)
        f = _features(r, season, hist, seasons)
        if f:
            f.drew = drew
            rows.append(f)
        hist.add(r.div, season, r.home, r.away, drew)
    return rows, hist, seasons


# ------------------------------------------------------------ model

def fit(rows: list[DrawRow], l2: float = 1.0) -> DrawModel:
    X = np.array([r.feats for r in rows])
    y = np.array([r.drew for r in rows], dtype=float)
    mean, scale = X.mean(0), X.std(0) + 1e-9
    Z = (X - mean) / scale
    A = np.hstack([np.ones((len(Z), 1)), Z])

    def loss(w):
        z = A @ w
        ll = np.sum(np.logaddexp(0, z) - y * z)
        return ll + 0.5 * l2 * np.sum(w[1:] ** 2)

    def grad(w):
        p = 1 / (1 + np.exp(-(A @ w)))
        g = A.T @ (p - y)
        g[1:] += l2 * w[1:]
        return g

    w0 = np.zeros(A.shape[1])
    res = minimize(loss, w0, jac=grad, method="L-BFGS-B")
    return DrawModel(res.x, mean, scale)


def _log_loss(p, y):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def backtest(rows: list[DrawRow], test_from_season: str, edge: float = 0.04) -> dict:
    """Train on seasons before `test_from_season`, test on it and later."""
    train = [r for r in rows if r.season < test_from_season]
    test = [r for r in rows if r.season >= test_from_season]
    model = fit(train)
    y = np.array([r.drew for r in test], dtype=float)
    p_model = np.array([model.predict(r.feats) for r in test])
    p_mkt = np.array([r.p_market for r in test])
    report = {
        "train_matches": len(train), "test_matches": len(test),
        "test_seasons": sorted({r.season for r in test}),
        "draw_rate": round(float(y.mean()), 4),
        "log_loss_model": round(_log_loss(p_model, y), 5),
        "log_loss_market": round(_log_loss(p_mkt, y), 5),
        "brier_model": round(float(np.mean((p_model - y) ** 2)), 5),
        "brier_market": round(float(np.mean((p_mkt - y) ** 2)), 5),
    }
    # Top picks per matchday, as the site shows them: highest model draw chance.
    by_day = defaultdict(list)
    for r, p in zip(test, p_model):
        by_day[r.day].append((p, r))
    top = [max(v, key=lambda t: t[0]) for v in by_day.values()]
    report["daily_top_pick_hit_rate"] = round(float(np.mean([r.drew for _, r in top])), 4)
    report["daily_top_pick_avg_odds"] = round(float(np.mean([r.odds_pre for _, r in top if r.odds_pre])), 3)
    report["daily_top_pick_roi_at_avg_odds"] = _roi([(r, 1.0) for _, r in top])
    # Value bets: model chance x average pre-match price beats 1 + edge.
    value = [(r, 1.0) for r, p in zip(test, p_model) if r.odds_pre and p * r.odds_pre >= 1 + edge]
    report["value_bets"] = len(value)
    report["value_roi_at_avg_odds"] = _roi(value)
    report["value_beat_close_rate"] = (
        round(float(np.mean([r.odds_pre > r.odds_close for r, _ in value if r.odds_close])), 4) if value else None)
    # Calibration by model-probability band.
    bands = []
    for lo, hi in ((0, 0.22), (0.22, 0.26), (0.26, 0.29), (0.29, 0.32), (0.32, 1)):
        sel = (p_model >= lo) & (p_model < hi)
        if sel.sum() >= 50:
            bands.append({"band": f"{lo:.2f}-{hi:.2f}", "games": int(sel.sum()),
                          "predicted": round(float(p_model[sel].mean()), 4),
                          "actual": round(float(y[sel].mean()), 4)})
    report["calibration"] = bands
    return report


def _roi(bets: list[tuple[DrawRow, float]]) -> float | None:
    bets = [(r, s) for r, s in bets if r.odds_pre]
    if not bets:
        return None
    staked = sum(s for _, s in bets)
    returned = sum(s * r.odds_pre for r, s in bets if r.drew)
    return round(returned / staked - 1, 4)


# ------------------------------------------------------------ daily use

def train_for_today(today: date) -> tuple[DrawModel, _History, list[str]]:
    rows, hist, seasons = build_dataset(today)
    test_from = seasons[-2]   # last full season plus the current one
    report = backtest(rows, test_from)
    model = fit(rows)         # final model uses every finished match
    model.report = report
    return model, hist, seasons


def todays_draws(today: date, model: DrawModel, hist: _History, seasons: list[str]) -> list[dict]:
    season = seasons[-1]
    out = []
    for f in load_fixtures():
        if f.date < today:
            continue
        row = _features(f, season, hist, seasons)
        if row is None:
            continue
        p = model.predict(row.feats)
        league, tier = DIVISIONS[f.div]
        out.append({"match_id": f.match_id, "div": f.div, "league": league, "tier": tier,
                    "home": f.home, "away": f.away,
                    "kickoff": f"{f.date.isoformat()} {f.time}", "p_draw": round(p, 4),
                    "p_market": round(row.p_market, 4), "odds_avg": row.odds_pre})
    return sorted(out, key=lambda d: d["p_draw"], reverse=True)


def rank_api_fixtures(fixtures: list[dict], model: DrawModel, hist: _History, seasons: list[str]) -> list[dict]:
    """Draw chances for API-Football fixtures worldwide. League and team draw
    rates come from the league book (16 extra leagues' history plus every
    result the engine has archived), shrunk toward 26% where data is thin."""
    from .leagues import book
    lb = book()
    out = []
    for f in fixtures:
        d, t = f["kickoff"].split(" ")
        raw = {k: str(v) for k, v in f["prices"].items()}
        row = MatchRow("API", date.fromisoformat(d), t, f["home"], f["away"], raw)
        m = _market(row)
        if m is None:
            continue
        pd, closeness, p_over = m
        lid = f["league_id"]
        team = (lb.team_rate(lid, f["home"]) + lb.team_rate(lid, f["away"])) / 2
        feats = DrawRow(f["id"], "API", seasons[-1], row.date, f["home"], f["away"], pd,
                        [math.log(pd / (1 - pd)), closeness, p_over, lb.league_rate(lid), team])
        p = model.predict(feats.feats)
        out.append({"match_id": f["id"], "div": "API", "league": f["league"], "tier": f["tier"],
                    "home": f["home"], "away": f["away"], "kickoff": f["kickoff"],
                    "p_draw": round(p, 4), "p_market": round(feats.p_market, 4),
                    "odds_avg": round(f["prices"]["AvgD"], 2),
                    "league_draw_rate": round(lb.league_rate(lid), 3), "league_games": lb.games(lid)})
    return out
