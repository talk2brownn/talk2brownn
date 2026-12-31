"""Ready-made daily slips from the day's price sheet.

The site can't read SportyBet, so each leg carries an *estimated* SportyBet
price: our fair price less SportyBet's typical margin for that kind of
market (measured from SportyBet screenshots: about 5% on main lines, 7% on
"A or B" and combos, 9% on stat markets and handball). Every leg also shows
the minimum price that would make it a value bet, so the user can check the
real SportyBet price before staking.

Slips are built for the highest chance of all legs winning:
  - "safest" slips at 2, 5, 10, 20, 50, 100, 200, 500 and 1,000+ odds,
  - the 30-game slip from the shortest, likeliest legs,
  - the safest singles of the day,
  - draws of the day from the draw model.
Margin is charged on every leg, so a slip's real chance is always shown.
"""

from __future__ import annotations

import math

from .ladder import best_slip
from .quotes import GUIDE_BOOK, guide_quote, main_line_text, near_main
from .value import RULES, TIER_BUFFER, Selection

# SportyBet's typical margin by sport and market type (screenshot measurements).
EST_MARGIN = {
    ("football", "main"): 0.055, ("football", "combo"): 0.07, ("football", "props"): 0.09,
    ("basketball", "main"): 0.05, ("handball", "main"): 0.09, ("hockey", "main"): 0.06,
    ("nfl", "main"): 0.05, ("rugby", "main"): 0.07, ("baseball", "main"): 0.05,
}
TARGETS = (2, 5, 10, 20, 50, 100, 200, 500, 1000)
LEG_MIN = 1.15
LEG_MAX_SMALL, LEG_MAX_BIG = 1.70, 2.20   # leg cap for slips up to 20 odds / above
MAX_SHARE_PER_SPORT = 0.5               # no sport takes more than half of a slip's legs
MEGA_MIN, MEGA_MAX, MEGA_SIZE = 1.10, 1.35, 30
TIER_PENALTY = {"A": 0.0, "B": 0.01, "C": 0.03}   # prefer leagues we price best
SINGLES = 15


def est_odds(p: float, sport: str, category: str) -> float:
    m = EST_MARGIN.get((sport, category), 0.07)
    return round(1 / (p * (1 + m)), 2)


def min_value_odds(p: float, sport: str, category: str, tier: str) -> float:
    edge = RULES[(sport, category)][2] + TIER_BUFFER.get(tier, 0.03)
    return round((1 + edge) / p, 2)


def offered(sport: str, market: str, p: float) -> bool:
    """Keep to lines SportyBet actually lists. Football markets are fixed lines;
    basketball has full ladders for game and team totals but only main lines for
    halves and quarters; the other sports list lines near the main one."""
    name = market.lower()
    if sport in ("football", "hockey"):
        return True
    if "quarter" in name:
        return p <= 0.62
    if "1st half" in name:
        return p <= 0.66
    if sport == "basketball":
        return True
    return p <= 0.80


def _legs(games: list[dict], lo: float, hi: float) -> list[Selection]:
    out = []
    for g in games:
        for name, category, p, _ in g["m"]:
            o = est_odds(p, g["sport"], category)
            near = near_main(g["sport"], name, g.get("inputs") or {})
            listed = near if near is not None else offered(g["sport"], name, p)
            if lo <= o <= hi and listed:
                # Tier penalty nudges near-ties toward the leagues we price best.
                p_rank = p * (1 - TIER_PENALTY.get(g["tier"], 0.03))
                out.append(Selection(g["sport"], category, g["id"], f"{g['home']} vs {g['away']}",
                                     name, "Yes", o, p_rank, g["tier"], g["kickoff"]))
    return out


def _leg_json(s: Selection, games_by_id: dict) -> dict:
    g = games_by_id[s.match_id]
    p = next(row[2] for row in g["m"] if row[0] == s.market)
    inputs = g.get("inputs") or {}
    min_odds = min_value_odds(p, s.sport, s.category, g["tier"])
    guide = guide_quote(s.sport, s.market, inputs.get("quotes") or {})
    return {"sport": s.sport, "match": s.match, "league": g["league"], "tier": g["tier"],
            "kickoff": g["kickoff"], "market": s.market, "probability": round(p, 4),
            "est_odds": s.odds, "fair_odds": round(1 / p, 2), "min_odds": min_odds,
            "source": main_line_text(s.sport, s.market, inputs),
            "guide_book": GUIDE_BOOK if guide else None, "guide_odds": guide,
            "guide_value": bool(guide and guide >= min_odds)}


def _slip_json(title: str, target: float | None, legs: list[Selection], games_by_id: dict) -> dict:
    lj = [_leg_json(s, games_by_id) for s in legs]
    odds = math.prod(x["est_odds"] for x in lj) if lj else 0.0
    chance = math.prod(x["probability"] for x in lj) if lj else 0.0
    return {"title": title, "target": target, "legs": lj, "est_total_odds": round(odds, 2),
            "chance": round(chance, 6), "one_in": round(1 / chance, 1) if chance else None}


def in_window(kickoff: str, start: str | None, end: str | None) -> bool:
    """Kickoffs are "YYYY-MM-DD HH:MM" Lagos time, so plain string order is time order."""
    return (start is None or kickoff > start) and (end is None or kickoff <= end)


def build(games: list[dict], draws: dict | None = None,
          start: str | None = None, end: str | None = None) -> dict:
    """start/end limit legs to games kicking off after `start` (now) and by
    `end` (next morning), so a slip never holds a game that has begun."""
    games = [g for g in games if in_window(g["kickoff"], start, end)]
    if draws:
        draws = {**draws, "picks": [d for d in draws["picks"] if in_window(d["kickoff"], start, end)]}
    games_by_id = {g["id"]: g for g in games}
    small, big = _legs(games, LEG_MIN, LEG_MAX_SMALL), _legs(games, LEG_MIN, LEG_MAX_BIG)
    slips = []
    for t in TARGETS:
        legs = _mixed_slip(small if t <= 20 else big, t)
        title = "1,000+ odds" if t == 1000 else f"{t} odds"
        slips.append(_slip_json(title, t, legs, games_by_id))

    best_per_match: dict[str, Selection] = {}
    for s in _legs(games, MEGA_MIN, MEGA_MAX):
        cur = best_per_match.get(s.match_id)
        if cur is None or s.probability > cur.probability:
            best_per_match[s.match_id] = s
    mega_legs = sorted(best_per_match.values(), key=lambda s: s.probability, reverse=True)[:MEGA_SIZE]
    mega = _slip_json("30-game slip", None, mega_legs, games_by_id)

    seen, singles = set(), []
    for s in sorted(_legs(games, 1.15, 1.60), key=lambda s: s.probability, reverse=True):
        if s.match_id not in seen:
            seen.add(s.match_id)
            singles.append(_leg_json(s, games_by_id))
        if len(singles) == SINGLES:
            break

    return {"slips": slips, "mega": mega, "singles": singles, "draws": _draws_json(draws)}


def _mixed_slip(pool: list[Selection], target: float) -> list[Selection]:
    """Best slip with no sport taking more than half the legs (rounded up)."""
    legs = best_slip(pool, target) or []
    for _ in range(40):
        counts: dict[str, int] = {}
        for s in legs:
            counts[s.sport] = counts.get(s.sport, 0) + 1
        cap = max(1, math.ceil(len(legs) * MAX_SHARE_PER_SPORT))
        over = [sp for sp, c in counts.items() if c > cap and len(counts) < len({x.sport for x in pool})]
        if not over or len(legs) <= 1:
            return legs
        # Drop the weakest leg of the dominant sport from the pool and retry.
        sport = over[0]
        weakest = min((s for s in legs if s.sport == sport), key=lambda s: s.probability)
        pool = [s for s in pool if not (s.match_id == weakest.match_id and s.sport == sport)]
        legs = best_slip(pool, target) or legs
    return legs


def _draws_json(draws: dict | None) -> dict | None:
    if not draws:
        return None
    picks = []
    for d in draws["picks"][:12]:
        p = d["p_draw"]
        picks.append({**d, "fair_odds": round(1 / p, 2), "est_odds": est_odds(p, "football", "main"),
                      "min_odds": min_value_odds(p, "football", "main", d.get("tier", "B"))})
    combos = []
    distinct = []
    for d in picks:
        if all(d["match_id"] != x["match_id"] for x in distinct):
            distinct.append(d)
    for n, name in ((2, "Draw double"), (3, "Draw treble")):
        if len(distinct) >= n:
            legs = distinct[:n]
            chance = math.prod(x["p_draw"] for x in legs)
            combos.append({"title": name, "legs": legs, "chance": round(chance, 5),
                           "est_total_odds": round(math.prod(x["est_odds"] for x in legs), 2),
                           "one_in": round(1 / chance, 1)})
    return {"picks": picks, "combos": combos, "report": draws.get("report", {})}
