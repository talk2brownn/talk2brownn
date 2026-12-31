"""Real bookmaker lines next to our picks.

For every game priced from API-Sports odds this module keeps:
  - the sharp main lines the prices were built from (Pinnacle where offered):
    the half-point line priced closest to even for the total, the handicap,
    each team's total and the 1st-half and 1st-quarter totals;
  - 1xBet's actual quotes. PariPesa runs on 1xBet's platform, so 1xBet's lines
    and prices are the closest guide the free feed has to PariPesa's (usually
    close, not guaranteed identical). SportyBet is not in any free feed.
It also decides whether a pick's line is near enough to the main line that a
Nigerian bookmaker will list it.
"""

from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from .odds import fair_probabilities
from .sheet import _pairs

GUIDE_BOOK = "1xBet"
LAGOS = ZoneInfo("Africa/Lagos")

# API-Sports bet names, per kind of line (they vary by sport).
BETS = {
    "total": ["Over/Under"],
    "h1_total": ["Over/Under 1st Half"],
    "q1_total": ["Over/Under 1st Qtr"], "q2_total": ["Over/Under 2nd Qtr"],
    "q3_total": ["Over/Under 3rd Qtr"], "q4_total": ["Over/Under 4th Qtr"],
    "p1_total": ["Over/Under (1st Period)"],
    "home_total": ["Total - Home", "Home Team Total Goals (Including OT)"],
    "away_total": ["Total - Away", "Away Team Total Goals (Including OT)"],
    "home_h1_total": ["Home Team Total Goals(1st Half)"],
    "away_h1_total": ["Away Team Total Goals(1st Half)"],
    "home_q1_total": ["Home Team Total Points (1st Quarter)"],
    "away_q1_total": ["Away Team Total Points (1st Quarter)"],
    "spread": ["Asian Handicap"],
    "winner2": ["Home/Away"], "winner3": ["3Way Result"],
    "double": ["Double Chance"], "btts": ["Both Teams To Score"],
}
FOOTBALL_BETS = {"result": "Match Winner", "total": "Goals Over/Under", "btts": "Both Teams Score",
                 "double": "Double Chance"}
KEEP = {b for names in BETS.values() for b in names} | set(FOOTBALL_BETS.values())

# How far (in points or goals) a pick's line may sit from the main line.
TOLERANCE = {
    "basketball": {"total": 10, "team": 6, "h1": 5, "q": 2.5, "spread": 6},
    "nfl": {"total": 7, "team": 5, "h1": 4, "q": 3, "spread": 7},
    "handball": {"total": 4, "team": 3, "h1": 3, "q": 2, "spread": 3},
    "rugby": {"total": 8, "team": 6, "h1": 5, "q": 3, "spread": 7},
}
_QUARTER = {"1st": "q1", "2nd": "q2", "3rd": "q3", "4th": "q4"}


def now_lagos() -> str:
    return datetime.now(LAGOS).strftime("%H:%M")


def _main_pair(values: list[dict], a: str, b: str) -> tuple[float, float, float] | None:
    best = None
    for line, (pa, pb) in _pairs(values, a, b).items():
        if abs(line - round(line)) != 0.5:
            continue
        p = fair_probabilities([pa, pb])[0]
        if best is None or abs(p - 0.5) < abs(best[0] - 0.5):
            best = (p, line, pa, pb)
    return None if best is None else (best[1], best[2], best[3])


def main_lines(bets: dict[str, list]) -> dict:
    out = {}
    for kind, names in BETS.items():
        values = next((bets[n] for n in names if n in bets), None)
        if not values or kind in ("winner2", "winner3", "double", "btts"):
            continue
        pair = _main_pair(values, "Home", "Away") if kind == "spread" else _main_pair(values, "Over", "Under")
        if pair:
            out[kind] = [pair[0], pair[1], pair[2]]
    return out


def book_quotes(odds_response: list[dict], book: str = GUIDE_BOOK) -> dict:
    """{bet name: {value: price}} for one bookmaker, limited to bets we use."""
    if not odds_response:
        return {}
    for b in odds_response[0].get("bookmakers") or []:
        if b["name"].lower() == book.lower():
            return {bet["name"]: {v["value"]: float(v["odd"]) for v in bet["values"] if v.get("odd")}
                    for bet in b["bets"] if bet["name"] in KEEP}
    return {}


def enrich(inputs: dict, odds_response: list[dict], bets: dict[str, list]) -> None:
    inputs["lines"] = main_lines(bets)
    inputs["quotes"] = {GUIDE_BOOK: book_quotes(odds_response)}
    inputs["priced_at"] = now_lagos()


# ------------------------------------------------------------ market parsing

def parse(market: str) -> dict:
    """Read our market names, e.g. "Home team over 53.5 (1st half)",
    "4th quarter under 59.5", "Away handicap +8.5", "Home -1.5"."""
    m = market.strip()
    low = m.lower()
    num = re.findall(r"[-+]?\d+(?:\.\d+)?", m.replace("(1st", "( ").replace("1X", ""))
    line = float(num[-1]) if num and re.search(r"(over|under|handicap|[+-]\d)", low) else None
    side = "over" if " over " in f" {low} " else "under" if " under " in f" {low} " else None
    period = "game"
    if "(1st half)" in low or low.startswith("1st half"):
        period = "h1"
    elif "(1st quarter)" in low:
        period = "q1"
    elif "quarter" in low:
        period = _QUARTER.get(low.split()[0], "q")
    elif "1st period" in low:
        period = "p1"
    team = "home" if low.startswith("home team") else "away" if low.startswith("away team") else None
    kind = "other"
    if side and team:
        kind = "team"
    elif side:
        kind = "total"
    elif "handicap" in low or re.match(r"^(home|away) [+-]\d", low):
        kind = "spread"
    elif low.startswith(("home win", "away win", "draw")) and "or" not in low:
        kind = "result"
    elif "(1x)" in low or "(x2)" in low or "(12)" in low:
        kind = "double"
    elif low == "both teams score":
        kind = "btts"
    who = "home" if low.startswith("home") else "away" if low.startswith("away") else "draw" if low.startswith("draw") else None
    return {"kind": kind, "side": side, "line": line, "period": period, "team": team, "who": who}


def _line_key(p: dict) -> str | None:
    if p["kind"] == "total":
        return {"game": "total", "h1": "h1_total", "q1": "q1_total", "q2": "q2_total",
                "q3": "q3_total", "q4": "q4_total", "p1": "p1_total"}.get(p["period"])
    if p["kind"] == "team":
        return {"game": f"{p['team']}_total", "h1": f"{p['team']}_h1_total",
                "q1": f"{p['team']}_q1_total"}.get(p["period"])
    if p["kind"] in ("spread", "result"):
        return "spread"
    return None


def _home_handicap(market: str, p: dict) -> float | None:
    """API-Sports quotes handicaps as the home side's line ('Away -3.5' is the
    away side of home -3.5). Convert our names to that convention."""
    if p["line"] is None:
        return None
    return p["line"] if p["who"] == "home" else -p["line"]


def guide_quote(sport: str, market: str, quotes: dict) -> float | None:
    """1xBet's price for exactly this market and line, if it quotes it."""
    q = quotes.get(GUIDE_BOOK) or {}
    if sport == "football":
        return _football_quote(market, q)
    p = parse(market)
    tries: list[tuple[str, str]] = []
    if p["kind"] in ("total", "team") and p["line"] is not None:
        value = f"{p['side'].title()} {p['line']:g}"
        for bet in BETS.get(_line_key(p) or "", []):
            tries.append((bet, value))
    elif p["kind"] == "spread":
        h = _home_handicap(market, p)
        if h is not None:
            tries.append(("Asian Handicap", f"{p['who'].title()} {h:+g}"))
    elif p["kind"] == "result":
        regulation = "(regulation)" in market.lower() or sport in ("rugby", "handball")
        if regulation or p["who"] == "draw":
            tries.append(("3Way Result", p["who"].title()))
        else:
            tries.append(("Home/Away", p["who"].title()))
    elif p["kind"] == "double":
        code = re.search(r"\((1X|X2|12)\)", market)
        if code:
            tries.append(("Double Chance", {"1X": "Home/Draw", "X2": "Draw/Away", "12": "Home/Away"}[code.group(1)]))
    elif p["kind"] == "btts":
        tries.append(("Both Teams To Score", "Yes"))
    for bet, value in tries:
        price = (q.get(bet) or {}).get(value)
        if price:
            return price
    return None


def main_line_text(sport: str, market: str, inputs: dict) -> str | None:
    """E.g. 'Pinnacle main total 208.5 (1.91/1.95) at 06:13'."""
    lines = inputs.get("lines") or {}
    p = parse(market)
    key = _line_key(p)
    if not key or key not in lines:
        return None
    line, a, b = lines[key]
    book = (inputs.get("bookmaker") or "").split("+")[0] or "Sharp"
    book = {"pncl": "Pinnacle"}.get(book.lower(), book)
    label = {"total": "total", "h1_total": "1st-half total", "q1_total": "1st-quarter total",
             "q2_total": "2nd-quarter total", "q3_total": "3rd-quarter total", "q4_total": "4th-quarter total",
             "p1_total": "1st-period total", "home_total": "home total", "away_total": "away total",
             "home_h1_total": "home 1st-half total", "away_h1_total": "away 1st-half total",
             "home_q1_total": "home 1st-quarter total", "away_q1_total": "away 1st-quarter total",
             "spread": "handicap"}[key]
    shown = f"home {line:+g}" if key == "spread" else f"{line:g}"
    at = f" at {inputs['priced_at']}" if inputs.get("priced_at") else ""
    return f"{book} main {label} {shown} ({a:.2f}/{b:.2f}){at}"


def near_main(sport: str, market: str, inputs: dict) -> bool | None:
    """True/False when the main line is known, None when it is not."""
    tol = TOLERANCE.get(sport)
    if not tol:
        return None
    lines = inputs.get("lines") or {}
    p = parse(market)
    key = _line_key(p)
    if p["kind"] in ("total", "team", "spread") and key in lines and p["line"] is not None:
        main = lines[key][0]
        if p["kind"] == "spread":
            return abs(_home_handicap(market, p) - main) <= tol["spread"]
        band = tol["team"] if p["kind"] == "team" else tol["q"] if p["period"].startswith("q") else \
            tol["h1"] if p["period"] == "h1" else tol["total"]
        return abs(p["line"] - main) <= band
    return None


def _football_quote(market: str, q: dict) -> float | None:
    """API-Football names for the main football markets."""
    m = market.strip()
    simple = {"Home win": ("Match Winner", "Home"), "Draw": ("Match Winner", "Draw"),
              "Away win": ("Match Winner", "Away"), "GG (both teams score)": ("Both Teams Score", "Yes"),
              "NG": ("Both Teams Score", "No"), "Home or Draw (1X)": ("Double Chance", "Home/Draw"),
              "Home or Away (12)": ("Double Chance", "Home/Away"), "Draw or Away (X2)": ("Double Chance", "Draw/Away")}
    if m in simple:
        bet, value = simple[m]
    else:
        hit = re.fullmatch(r"(Over|Under) (\d+\.5)", m)
        if not hit:
            return None
        bet, value = "Goals Over/Under", f"{hit.group(1)} {hit.group(2)}"
    return (q.get(bet) or {}).get(value)
