"""Export the day's price sheet for the website.

Writes compact JSON the browser can load quickly on mobile data:
  <out>/latest.json                 {"date": "YYYY-MM-DD"}
  <out>/<date>/index.json           sports, counts, value rules, generated time
  <out>/<date>/<sport>.json         games with [market, category, probability, min odds]

  python -m edge.export --date 2026-11-22 --out ../web/public/data
"""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import daily_picks
from .today import OUTPUT_DIR, SPORTS
from .value import ABSOLUTE_MIN_ODDS, MEGA_MAX_ODDS, MEGA_MIN_ODDS, RULES, TIER_BUFFER

DEFAULT_OUT = Path(__file__).resolve().parents[2] / "web" / "public" / "data"


LAGOS = ZoneInfo("Africa/Lagos")


def lagos_kickoff(game: dict) -> str:
    """API-Sports times are already Lagos time; football-data.co.uk gives UK time."""
    if game["sport"] != "football" or str(game.get("match_id", "")).startswith("af:"):
        return game["kickoff"]
    try:
        uk = datetime.strptime(game["kickoff"], "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo("Europe/London"))
    except ValueError:
        return game["kickoff"]
    return uk.astimezone(LAGOS).strftime("%Y-%m-%d %H:%M")


def compact(game: dict) -> dict:
    return {
        "id": game["match_id"], "sport": game["sport"], "league": game["league"],
        "tier": game["tier"], "kickoff": lagos_kickoff(game), "home": game["home"],
        "away": game["away"], "inputs": game["inputs"],
        "m": [[x["market"], x["category"], round(x["probability"], 4), round(x["min_odds"], 2)]
              for x in game["markets"]],
    }


def export(day: date, out: Path) -> dict:
    src = OUTPUT_DIR / day.isoformat()
    dst = out / day.isoformat()
    dst.mkdir(parents=True, exist_ok=True)
    counts = {}
    for sport in SPORTS:
        f = src / f"{sport}.json"
        if not f.exists():
            continue
        games = [compact(g) for g in json.loads(f.read_text())]
        games.sort(key=lambda g: (g["kickoff"], g["league"]))
        (dst / f"{sport}.json").write_text(json.dumps(games, separators=(",", ":")))
        counts[sport] = len(games)
    all_games = []
    for sport in counts:
        all_games += json.loads((dst / f"{sport}.json").read_text())
    draws_file = src / "draws.json"
    draws = json.loads(draws_file.read_text()) if draws_file.exists() else None
    if draws:
        for d in draws["picks"]:
            d["kickoff"] = lagos_kickoff({"sport": "football", "kickoff": d["kickoff"], "match_id": d["match_id"]})
    # Slips use games from now (with 10 minutes' margin) until 06:00 Lagos the
    # next morning, which also covers US evening games played after midnight.
    now = datetime.now(LAGOS) + timedelta(minutes=10)
    start = max(now, datetime.combine(day, time(0, 0), LAGOS)).strftime("%Y-%m-%d %H:%M")
    end = datetime.combine(day + timedelta(days=1), time(6, 0), LAGOS).strftime("%Y-%m-%d %H:%M")
    picks = daily_picks.build(all_games, draws, start, end)
    picks["window"] = {"from": start, "to": end}
    picks["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    (dst / "picks.json").write_text(json.dumps(picks, separators=(",", ":")))
    index = {
        "date": day.isoformat(),
        "picks": True,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sports": counts,
        "rules": {f"{s}/{c}": {"min": lo, "max": hi, "edge": e} for (s, c), (lo, hi, e) in RULES.items()},
        "tier_buffer": TIER_BUFFER,
        "absolute_min_odds": ABSOLUTE_MIN_ODDS,
        "mega": {"min": MEGA_MIN_ODDS, "max": MEGA_MAX_ODDS, "size": 30},
    }
    (dst / "index.json").write_text(json.dumps(index, indent=1))
    (out / "latest.json").write_text(json.dumps({"date": day.isoformat()}))
    return index


def archive_odds(day: date, dest: Path) -> int:
    """Save every odds snapshot logged on `day` as a gzipped CSV, so the price
    history survives even when the machine running the engine does not."""
    import csv
    import gzip

    from .data import store

    con = store.connect()
    rows = con.execute("SELECT * FROM odds_snapshots WHERE substr(taken_at, 1, 10) = ?",
                       (day.isoformat(),)).fetchall()
    dest.mkdir(parents=True, exist_ok=True)
    with gzip.open(dest / f"{day.isoformat()}.csv.gz", "wt", newline="") as fh:
        csv.writer(fh).writerows(rows)
    return len(rows)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", type=date.fromisoformat, default=date.today())
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--archive-odds", type=Path, help="also save today's odds snapshots here")
    args = ap.parse_args()
    index = export(args.date, args.out)
    print(f"exported {sum(index['sports'].values())} games for {index['date']} -> {args.out}")
    if args.archive_odds:
        print(f"archived {archive_odds(args.date, args.archive_odds)} odds snapshots -> {args.archive_odds}")


if __name__ == "__main__":
    main()
