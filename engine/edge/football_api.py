"""Football outside football-data.co.uk's 22 European leagues, from API-Football.

football-data.co.uk only lists its European divisions, so on days they don't
play (31 December, international breaks, summer) the site had no football and
no draws. API-Football lists fixtures worldwide with odds from several
bookmakers on the free plan. Here each fixture's expected goals are read off
the average of the bookmakers' 1X2 and Over/Under 2.5 prices (margin removed),
and every football market is priced from that, as for the European leagues.
These leagues have no results history in the engine, so they are tier C
(extra edge required) unless listed below.
"""

from __future__ import annotations

import statistics
import zlib
from datetime import date

from .data.apisports import MAX_ODDS, ApiError, get, half_rank
from .leagues import book, record_results
from .football import FootballMatch, xg_from_market
from .football_day import price_match
from .odds import fair_probabilities
from .sheet import PricedGame

# API-Football league ids of the divisions football-data.co.uk already covers.
FOOTBALL_DATA_LEAGUES = {
    "E0": 39, "E1": 40, "E2": 41, "E3": 42, "EC": 43, "SC0": 179, "SC1": 180, "SC2": 183, "SC3": 184,
    "D1": 78, "D2": 79, "I1": 135, "I2": 136, "SP1": 140, "SP2": 141, "F1": 61, "F2": 62,
    "N1": 88, "B1": 144, "P1": 94, "T1": 203, "G1": 197,
}
# Strong leagues outside football-data.co.uk, priced as tier B.
TIER_B = {2, 3, 848, 307, 253, 71, 128, 262, 98, 292, 113, 103, 119, 218, 207, 235, 106, 283, 210}


def _avg(books: list[dict], bet: str, values: tuple[str, ...]) -> list[float] | None:
    rows = []
    for b in books:
        for x in b["bets"]:
            if x["name"] == bet:
                prices = {v["value"]: float(v["odd"]) for v in x["values"] if v.get("odd")}
                if all(prices.get(k, 0) > 1 for k in values):
                    rows.append([prices[k] for k in values])
    if not rows:
        return None
    return [statistics.mean(col) for col in zip(*rows)]


def market_prices(odds_response: list[dict]) -> dict | None:
    """Average 1X2 and Over/Under 2.5 prices across the bookmakers quoted."""
    if not odds_response:
        return None
    books = odds_response[0].get("bookmakers") or []
    x12 = _avg(books, "Match Winner", ("Home", "Draw", "Away"))
    ou = _avg(books, "Goals Over/Under", ("Over 2.5", "Under 2.5"))
    if not x12 or not ou:
        return None
    return {"AvgH": x12[0], "AvgD": x12[1], "AvgA": x12[2], "Avg>2.5": ou[0], "Avg<2.5": ou[1],
            "books": len(books)}


def fixtures(day: date, skip_leagues: set[int]) -> list[dict]:
    """Today's not-started fixtures outside the football-data leagues, with odds."""
    try:
        fx = get("football", "fixtures", 2, date=day.isoformat(), timezone="Africa/Lagos")
    except ApiError:
        return []
    record_results(fx, day.isoformat())   # every finished match teaches the league draw rates
    todo = [f for f in fx if f["fixture"]["status"]["short"] == "NS" and f["league"]["id"] not in skip_leagues]
    lb = book()
    # Spend the allowance on draw-prone leagues first (their draw rate, a small
    # nudge for leagues we price well), earlier games in the morning run.
    todo.sort(key=lambda f: (half_rank(f["fixture"]["date"][:16].replace("T", " ")),
                             -(lb.league_rate(f["league"]["id"]) + (0.01 if f["league"]["id"] in TIER_B else 0)),
                             f["fixture"]["date"]))
    out = []
    for f in todo[:MAX_ODDS]:
        try:
            o = get("football", "odds", 2, fixture=f["fixture"]["id"])
        except ApiError:
            continue
        prices = market_prices(o)
        if not prices:
            continue
        out.append({
            "id": f"af:{f['fixture']['id']}", "league_id": f["league"]["id"],
            "league": f"{f['league']['country']} {f['league']['name']}".strip(),
            "tier": "B" if f["league"]["id"] in TIER_B else "C",
            "kickoff": f["fixture"]["date"][:16].replace("T", " "),
            "home": f["teams"]["home"]["name"], "away": f["teams"]["away"]["name"],
            "prices": prices, "odds": o,
        })
    return out


def run(day: date, skip_leagues: set[int], n_sims: int = 20_000) -> list[PricedGame]:
    from .quotes import GUIDE_BOOK, book_quotes, now_lagos

    games = []
    for f in fixtures(day, skip_leagues):
        p = f["prices"]
        if not -0.03 <= sum(1 / p[k] for k in ("AvgH", "AvgD", "AvgA")) - 1 <= 0.15:
            continue
        ph, _, pa = fair_probabilities([p["AvgH"], p["AvgD"], p["AvgA"]], "power")
        po = fair_probabilities([p["Avg>2.5"], p["Avg<2.5"]], "power")[0]
        xg = xg_from_market(ph, pa, po)
        if not all(0.15 <= g <= 4.5 for g in xg):
            continue
        inputs = {"xg": [round(x, 2) for x in xg], "xg_market": [round(x, 2) for x in xg], "xg_model": None,
                  "bookmaker": f"average of {p['books']} bookmakers", "priced_at": now_lagos(),
                  "quotes": {GUIDE_BOOK: book_quotes(f["odds"])}}
        pg = PricedGame("football", f["id"], f["league"], f["tier"], f["kickoff"], f["home"], f["away"], inputs)
        pg.markets = price_match(FootballMatch(xg[0], xg[1]), f["tier"], n_sims, seed=zlib.crc32(f["id"].encode()))
        games.append(pg)
    return games
