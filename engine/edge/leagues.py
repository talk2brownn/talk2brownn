"""What the engine knows about football leagues outside football-data.co.uk's
22 European divisions: how often each league, and each team, draws.

Two sources, both free:
  1. football-data.co.uk's "extra leagues" files: years of results for 16
     more leagues (Brazil, Argentina, MLS, Japan, Mexico, China, Scandinavia,
     Poland, Romania, Russia, Austria, Switzerland, Ireland).
  2. A results archive the engine builds itself: every finished match in the
     daily API-Football fixture list is saved to engine/history/football_results/,
     so every league worldwide gets its own draw rate as the days go by.
Rates are shrunk toward a typical 26% until a league or team has enough games.
"""

from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
from collections import defaultdict, deque
from datetime import datetime
from pathlib import Path

from .data.http import fetch

TYPICAL_DRAW_RATE = 0.26
LEAGUE_PRIOR_GAMES = 50
TEAM_PRIOR_GAMES = 10
TEAM_WINDOW = 20
RESULTS_DIR = Path(__file__).resolve().parents[1] / "history" / "football_results"

# football-data.co.uk extra-league code -> API-Football league id.
EXTRA_LEAGUES = {"ARG": 128, "AUT": 218, "BRA": 71, "CHN": 169, "DNK": 119, "FIN": 244, "IRL": 357,
                 "JPN": 98, "MEX": 262, "NOR": 103, "POL": 106, "ROU": 283, "RUS": 235, "SWE": 113,
                 "SWZ": 207, "USA": 253}
_DROP = {"fc", "cf", "sc", "ac", "afc", "cd", "ca", "club", "de", "fk", "if", "sk", "bk", "ec", "se", "the"}


def norm(name: str) -> str:
    """Team names differ between sources ("Flamengo RJ" / "Flamengo"), so match
    on lower-case, accent-free words without club suffixes."""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    words = [w for w in re.split(r"[^a-z0-9]+", s) if w and w not in _DROP]
    return " ".join(words)


class LeagueBook:
    def __init__(self):
        self.league = defaultdict(lambda: [0, 0])                       # id -> [draws, games]
        self.team = defaultdict(lambda: deque(maxlen=TEAM_WINDOW))      # (id, team) -> recent draws

    def add(self, league_id: int, home: str, away: str, drew: int) -> None:
        tally = self.league[league_id]
        tally[0] += drew
        tally[1] += 1
        self.team[(league_id, norm(home))].append(drew)
        self.team[(league_id, norm(away))].append(drew)

    def league_rate(self, league_id: int) -> float:
        d, g = self.league.get(league_id, (0, 0))
        return (d + TYPICAL_DRAW_RATE * LEAGUE_PRIOR_GAMES) / (g + LEAGUE_PRIOR_GAMES)

    def team_rate(self, league_id: int, team: str) -> float:
        league = self.league_rate(league_id)
        h = self.team.get((league_id, norm(team)), ())
        return (sum(h) + TEAM_PRIOR_GAMES * league) / (len(h) + TEAM_PRIOR_GAMES)

    def games(self, league_id: int) -> int:
        return self.league.get(league_id, (0, 0))[1]


_BOOK: LeagueBook | None = None


def book() -> LeagueBook:
    global _BOOK
    if _BOOK is None:
        _BOOK = _load()
    return _BOOK


def _load() -> LeagueBook:
    b = LeagueBook()
    rows = []
    for code, lid in EXTRA_LEAGUES.items():
        try:
            body = fetch(f"https://www.football-data.co.uk/new/{code}.csv", f"fd/new/{code}.csv", 24)
        except Exception:
            continue
        for r in csv.DictReader(io.StringIO(body.decode("utf-8-sig", "replace"))):
            try:
                d = datetime.strptime(r["Date"], "%d/%m/%Y")
                hg, ag = int(r["HG"]), int(r["AG"])
            except (KeyError, ValueError):
                continue
            if d.year >= datetime.now().year - 4:
                rows.append((d, lid, r["Home"], r["Away"], int(hg == ag)))
    for f in sorted(RESULTS_DIR.glob("*.json")) if RESULTS_DIR.exists() else []:
        for r in json.loads(f.read_text()):
            rows.append((datetime.fromisoformat(r["date"]), r["league_id"], r["home"], r["away"], int(r["hg"] == r["ag"])))
    for _, lid, home, away, drew in sorted(rows, key=lambda x: x[0]):
        b.add(lid, home, away, drew)
    return b


def record_results(fixtures_response: list[dict], day: str) -> int:
    """Save the finished matches from a day's API-Football fixture list."""
    done = []
    for f in fixtures_response:
        if f["fixture"]["status"]["short"] not in ("FT", "AET", "PEN"):
            continue
        hg, ag = f["goals"]["home"], f["goals"]["away"]
        if hg is None or ag is None:
            continue
        done.append({"id": f["fixture"]["id"], "date": f["fixture"]["date"][:10], "league_id": f["league"]["id"],
                     "league": f"{f['league']['country']} {f['league']['name']}", "home": f["teams"]["home"]["name"],
                     "away": f["teams"]["away"]["name"], "hg": hg, "ag": ag})
    if not done:
        return 0
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / f"{day}.json"
    old = {r["id"]: r for r in json.loads(path.read_text())} if path.exists() else {}
    old.update({r["id"]: r for r in done})
    path.write_text(json.dumps(sorted(old.values(), key=lambda r: r["id"]), separators=(",", ":")))
    return len(done)
