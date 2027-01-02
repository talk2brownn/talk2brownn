import itertools
from datetime import date
import math

import numpy as np
import pytest

from edge.basketball import BasketballMatch
from edge.football import FootballMatch, Result, fit_dixon_coles, simulate_paths
from edge.handball import handball_grid
from edge.ladder import best_slip, build_ladder, build_mega_slip
from edge.odds import fair_probabilities, margin
from edge.value import Selection, check


# ------------------------------------------------------------------ odds

def test_margin_matches_hand_calculation():
    # Hadsten 1X2 from the user's SportyBet video: about 10%.
    assert margin([1.82, 8.00, 2.35]) == pytest.approx(0.100, abs=0.002)


@pytest.mark.parametrize("method", ["multiplicative", "power", "shin"])
def test_fair_probabilities_sum_to_one(method):
    p = fair_probabilities([1.82, 8.00, 2.35], method)
    assert sum(p) == pytest.approx(1.0)
    assert all(0 < x < 1 for x in p)


def test_power_takes_more_margin_from_longshots():
    mult = fair_probabilities([1.20, 13.0, 5.90], "multiplicative")
    power = fair_probabilities([1.20, 13.0, 5.90], "power")
    assert power[0] > mult[0] and power[1] < mult[1]


# ------------------------------------------------------------------ football grid

def test_grid_is_consistent():
    m = FootballMatch(1.6, 1.1)
    g = m.full
    assert g.home_win() + g.draw() + g.away_win() == pytest.approx(1.0)
    over, home = g.total_over(2.5), g.home_win()
    both = g.prob(lambda h, a: (h > a) & (h + a > 2.5))
    either = g.prob(lambda h, a: (h > a) | (h + a > 2.5))
    assert either == pytest.approx(home + over - both)
    # Home win and Over 2.5 are positively correlated.
    assert both > home * over


def test_half_markets():
    m = FootballMatch(1.6, 1.1)
    hs = m.highest_scoring_half()
    assert sum(hs.values()) == pytest.approx(1.0)
    assert hs["second"] > hs["first"]  # 55% of goals come after the break
    assert m.both_halves_over(1.5) < m.first_half.total_over(1.5)


def test_dixon_coles_recovers_team_strength():
    rng = np.random.default_rng(1)
    teams = [f"T{i}" for i in range(8)]
    attack = dict(zip(teams, np.linspace(-0.4, 0.4, 8)))
    results = []
    for _ in range(6):
        for h, a in itertools.permutations(teams, 2):
            lam = math.exp(attack[h] - 0.5 * attack[a] + 0.25)
            mu = math.exp(attack[a] - 0.5 * attack[h])
            results.append(Result(h, a, rng.poisson(lam), rng.poisson(mu)))
    model = fit_dixon_coles(results, decay=0.0)
    fitted = [model.attack[t] for t in teams]
    assert np.corrcoef(fitted, list(attack.values()))[0, 1] > 0.9
    assert model.home_advantage == pytest.approx(0.25, abs=0.12)


def test_path_markets_are_bounded_by_grid():
    stats = simulate_paths(1.8, 0.9, n_sims=40_000, seed=7)
    g = FootballMatch(1.8, 0.9).full
    # Leading by 1 at some point is at least as likely as winning.
    assert stats.lead_by_at_any_time(1, "home") >= g.home_win() - 0.02
    # Three home goals in a row needs at least three home goals.
    assert stats.goals_in_a_row(3, "home") <= g.team_over("home", 2.5) + 0.01
    assert stats.home_goals.mean() == pytest.approx(1.8, rel=0.1)


# ------------------------------------------------------------------ basketball / handball

def test_basketball_symmetry_and_lines():
    m = BasketballMatch(115, 115)
    assert m.win("home") == pytest.approx(0.5)
    assert m.total_over(230 - 0.5) > 0.5 > m.total_over(230 + 0.5)
    assert m.total_over(115, "1h") == pytest.approx(0.5)
    assert m.win_by_at_least("home", 6) < m.win("home")


def test_handball_grid():
    g = handball_grid(30, 28)
    assert g.home_win() + g.draw() + g.away_win() == pytest.approx(1.0)
    assert 0.04 < g.draw() < 0.12
    assert g.home_win() > g.away_win()


# ------------------------------------------------------------------ value + ladder

def sel(i, odds, p, sport="football", category="main", match=None):
    return Selection(sport, category, match or f"m{i}", f"Match {i}", "Over 2.5", "Yes", odds, p)


def test_value_filter():
    assert check(sel(1, 1.90, 0.56))[0]           # +6.4% edge
    assert not check(sel(2, 1.90, 0.53))[0]       # +0.7%: not enough
    assert not check(sel(3, 1.05, 0.99))[0]       # below the odds floor
    assert not check(sel(4, 1.90, 0.56, "handball"))[0]  # handball needs 7%


def test_best_slip_matches_brute_force():
    rng = np.random.default_rng(3)
    picks = []
    for i in range(9):
        o = float(rng.uniform(1.3, 2.2))
        picks.append(sel(i, o, (1.06 + rng.uniform(0, 0.06)) / o))
    picks.append(sel(99, 1.6, 0.68, match="m0"))  # second leg on match m0
    target = 10
    got = best_slip(picks, target)
    best_p = 0
    for r in range(1, len(picks) + 1):
        for combo in itertools.combinations(picks, r):
            if len({s.match_id for s in combo}) < r:
                continue
            if math.prod(s.odds for s in combo) >= target:
                best_p = max(best_p, math.prod(s.probability for s in combo))
    assert got is not None
    assert math.prod(s.odds for s in got) >= target
    assert len({s.match_id for s in got}) == len(got)
    assert math.prod(s.probability for s in got) == pytest.approx(best_p, rel=0.01)


def test_ladder_leaves_unreachable_rungs_empty():
    picks = [sel(i, 1.8, 0.6) for i in range(3)]  # max combined odds ~5.8
    slips = build_ladder(picks, rungs=(2, 5, 10))
    assert slips[0].legs and slips[1].legs
    assert not slips[2].legs and "not enough" in slips[2].note


def test_mega_slip_never_pads():
    picks = [sel(i, 1.25, 0.85, category="combo") for i in range(12)]
    picks += [sel(100 + i, 1.25, 0.79, category="combo") for i in range(10)]  # no edge
    slip = build_mega_slip(picks)
    assert len(slip.legs) == 12
    assert "only 12" in slip.note
    assert slip.expected_return > 1


# ------------------------------------------------------------------ daily pipeline

def test_catalogue_complements_and_blend():
    from edge.football_day import blend, market_catalogue, price_match
    m = FootballMatch(1.7, 1.0)
    cat = {name: p for name, _, p in market_catalogue(m, simulate_paths(1.7, 1.0, 5000, seed=1))}
    assert cat["Over 2.5"] + cat["Under 2.5"] == pytest.approx(1.0)
    assert cat["GG (both teams score)"] + cat["NG"] == pytest.approx(1.0)
    assert cat["Home or Over 2.5"] >= max(cat["Home win"], cat["Over 2.5"])
    priced = price_match(m, "A", n_sims=5000)
    assert all(x.min_odds > x.fair_odds for x in priced)
    assert blend((1.0, 1.0), (4.0, 1.0), 0.5) == pytest.approx((2.0, 1.0))
    assert blend(None, (1.2, 0.9), 0.8) == (1.2, 0.9)


def test_reading_bookmaker_lines():
    from edge.sheet import implied_margin, implied_total
    # A fair 50/50 total at 213.5 implies an expected total of 213.5.
    vals = [{"value": "Over 213.5", "odd": "1.95"}, {"value": "Under 213.5", "odd": "1.95"},
            {"value": "Over 214", "odd": "1.90"}, {"value": "Under 214", "odd": "2.00"}]
    assert implied_total(vals, 18) == pytest.approx(213.5)
    # Home -4.5 at even money: home expected to win by 4.5.
    hc = [{"value": "Home -4.5", "odd": "1.91"}, {"value": "Away -4.5", "odd": "1.91"}]
    assert implied_margin(hc, 12) == pytest.approx(4.5)
    # Home favoured to cover -4.5 -> expected margin above 4.5.
    hc2 = [{"value": "Home -4.5", "odd": "1.60"}, {"value": "Away -4.5", "odd": "2.40"}]
    assert implied_margin(hc2, 12) > 4.5


def test_basketball_and_handball_catalogues():
    from edge.basketball_day import catalogue as bb_cat
    from edge.handball_day import catalogue as hb_cat
    bb = {n: p for n, _, p in bb_cat(BasketballMatch(112, 106))}
    assert bb["Home win"] + bb["Away win"] == pytest.approx(1.0)
    assert all(0 < p < 1 for p in bb.values())
    hb = {n: p for n, _, p in hb_cat(30, 27)}
    assert hb["Home win"] + hb["Draw"] + hb["Away win"] == pytest.approx(1.0)


# ------------------------------------------------------------------ added sports

def _v(pairs):
    return [{"value": k, "odd": str(v)} for k, v in pairs]


def test_hockey_entries_match_market():
    from edge.multisport_day import hockey_entries
    bets = {"3Way Result": _v([("Home", 2.9), ("Draw", 4.0), ("Away", 1.95)]),
            "Over/Under": _v([("Over 5.5", 1.9), ("Under 5.5", 1.9)])}
    entries, inputs = hockey_entries(bets)
    e = {n: p for n, _, p in entries}
    assert e["Home win (regulation)"] + e["Draw (regulation)"] + e["Away win (regulation)"] == pytest.approx(1.0)
    assert e["Home win incl. OT"] + e["Away win incl. OT"] == pytest.approx(1.0)
    assert inputs["away_goals"] > inputs["home_goals"]
    assert e["Over 5.5"] == pytest.approx(0.5, abs=0.03)


def test_nfl_key_numbers_and_rugby_draws():
    from edge.points import PointsMatch
    nfl = PointsMatch("nfl", 24, 21)
    pmf = dict(zip(nfl.margins.tolist(), nfl.margin_pmf.tolist()))
    assert pmf[3] > pmf[2] and pmf[3] > pmf[5] and pmf[7] > pmf[8]   # key numbers
    assert nfl.win_two_way("home") + nfl.win_two_way("away") == pytest.approx(1.0)
    assert nfl.handicap("home", -2.5) > nfl.handicap("home", -3.5)
    rugby = PointsMatch("rugby", 25, 25)
    assert 0.01 < rugby.draw() < 0.06
    assert rugby.home_win() == pytest.approx(rugby.away_win())


def test_points_and_baseball_entries():
    from edge.multisport_day import baseball_entries, points_entries
    nfl_bets = {"Over/Under": _v([("Over 44.5", 1.91), ("Under 44.5", 1.91)]),
                "Asian Handicap": _v([("Home -3.5", 1.91), ("Away -3.5", 1.91)])}
    entries, inputs = points_entries("nfl", nfl_bets)
    assert inputs["total"] == pytest.approx(44.5) and inputs["margin"] == pytest.approx(3.5)
    assert all(0 < p < 1 for _, _, p in entries)
    mlb = {"Home/Away": _v([("Home", 1.70), ("Away", 2.20)]),
           "Over/Under": _v([("Over 8.5", 1.91), ("Under 8.5", 1.91)])}
    entries, inputs = baseball_entries(mlb)
    e = {n: p for n, _, p in entries}
    assert e["Home win"] + e["Away win"] == pytest.approx(1.0)
    assert e["Home win"] > 0.5


def test_one_failing_sport_does_not_stop_the_run(monkeypatch, tmp_path, capsys):
    import sys
    from edge import today

    def fake_price_sport(sport, day, divisions, con):
        if sport == "basketball":
            raise RuntimeError("HTTP Error 403: Forbidden")
        return []

    monkeypatch.setattr(today, "price_sport", fake_price_sport)
    monkeypatch.setattr(today, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(sys, "argv", ["edge.today", "--date", "2026-12-26", "--no-log", "--no-draws",
                                      "--sport", "football", "--sport", "basketball", "--sport", "hockey"])
    today.main()  # must not raise
    out = capsys.readouterr().out
    assert "basketball: skipped" in out and "WARNING" in out
    written = sorted(p.name for p in (tmp_path / "2026-12-26").iterdir())
    assert written == ["football.json", "hockey.json"]

    monkeypatch.setattr(today, "price_sport", lambda *a: (_ for _ in ()).throw(RuntimeError("down")))
    with pytest.raises(SystemExit):
        today.main()  # every sport failing is still an error


# ------------------------------------------------------------------ daily slips and draws

def _games(n=12):
    gs = []
    for i in range(n):
        sport = ["football", "basketball", "hockey"][i % 3]
        gs.append({"id": f"g{i}", "sport": sport, "league": "L", "tier": "A", "kickoff": "2026-12-28 15:00",
                   "home": f"H{i}", "away": f"A{i}",
                   "m": [["Over 1.5", "main", 0.72, 1.45], ["Home win", "main", 0.55, 1.9],
                         ["Home or Draw (1X)", "main", 0.80, 1.31], ["4th quarter under 63.5", "main", 0.83, 1.25]]})
    return gs


def test_daily_slips_reach_targets_one_leg_per_match():
    from edge.daily_picks import build, offered
    picks = build(_games())
    for slip in picks["slips"]:
        if not slip["legs"]:
            continue
        assert slip["est_total_odds"] >= slip["target"] * 0.99
        assert len({l["match"] for l in slip["legs"]}) == len(slip["legs"])
        assert math.prod(l["probability"] for l in slip["legs"]) == pytest.approx(slip["chance"], rel=1e-3)
        assert all(l["min_odds"] > l["fair_odds"] for l in slip["legs"])
    assert picks["slips"][0]["legs"], "a 2-odds slip should always be possible"
    assert not offered("basketball", "4th quarter under 63.5", 0.83)
    assert offered("basketball", "Total over 229.5", 0.83)
    assert all("4th quarter" not in l["market"] for s in picks["slips"] for l in s["legs"])


def test_draw_model_learns_and_reports():
    import numpy as np
    from edge.draws import DrawRow, backtest, fit
    rng = np.random.default_rng(5)
    rows = []
    for i in range(6000):
        p_mkt = rng.uniform(0.18, 0.32)
        close = rng.uniform(0, 0.6)
        true_p = min(0.6, p_mkt + 0.25 * (0.3 - close))   # even games draw clearly more
        drew = int(rng.random() < true_p)
        season = "2425" if i < 4500 else "2526"
        rows.append(DrawRow(f"m{i}", "E0", season, date(2026, 1, 1 + i % 28), "H", "A", p_mkt,
                            [math.log(p_mkt / (1 - p_mkt)), close, 0.5, 0.26, 0.26],
                            drew=drew, odds_pre=round(0.95 / p_mkt, 2)))
    model = fit(rows)
    assert 0 < model.predict(rows[0].feats) < 1
    report = backtest(rows, "2526")
    assert report["test_matches"] == 1500
    assert report["log_loss_model"] < report["log_loss_market"]   # it learned the closeness effect


def test_slips_skip_games_outside_the_window():
    from edge.daily_picks import build
    gs = _games()
    gs[0]["kickoff"] = "2026-12-28 09:00"   # already started
    gs[1]["kickoff"] = "2026-12-29 15:00"   # after the window
    picks = build(gs, None, start="2026-12-28 10:00", end="2026-12-29 06:00")
    used = {l["match"] for s in picks["slips"] + [picks["mega"]] for l in s["legs"]} | {l["match"] for l in picks["singles"]}
    assert "H0 vs A0" not in used and "H1 vs A1" not in used
    assert used, "games inside the window are still used"


# ------------------------------------------------------------------ real lines and guide prices

def test_market_parsing_and_guide_quotes():
    from edge.quotes import guide_quote, main_line_text, main_lines, near_main, parse
    p = parse("Home team over 53.5 (1st half)")
    assert (p["kind"], p["team"], p["period"], p["line"]) == ("team", "home", "h1", 53.5)
    assert parse("4th quarter under 59.5")["period"] == "q4"
    assert parse("Home -1.5")["kind"] == "spread" and parse("Home by 6+")["line"] is None
    q = {"1xBet": {"Over/Under": {"Under 218.5": 1.30}, "Asian Handicap": {"Away -8.5": 1.90},
                   "Home/Away": {"Home": 1.20}, "3Way Result": {"Draw": 3.4}}}
    assert guide_quote("basketball", "Total under 218.5", q) == 1.30
    assert guide_quote("nfl", "Away handicap +8.5", q) == 1.90     # API quotes the home side's line
    assert guide_quote("basketball", "Home win", q) == 1.20
    assert guide_quote("rugby", "Draw", q) == 3.4
    assert guide_quote("basketball", "Total over 300.5", q) is None
    bets = {"Over/Under": [{"value": "Over 208.5", "odd": "1.91"}, {"value": "Under 208.5", "odd": "1.95"},
                           {"value": "Over 215.5", "odd": "2.60"}, {"value": "Under 215.5", "odd": "1.50"}]}
    lines = main_lines(bets)
    assert lines["total"][0] == 208.5
    inp = {"lines": lines, "bookmaker": "Pncl", "priced_at": "06:13"}
    assert main_line_text("basketball", "Total under 218.5", inp) == "Pinnacle main total 208.5 (1.91/1.95) at 06:13"
    assert near_main("basketball", "Total under 218.5", inp) is True
    assert near_main("basketball", "Total under 222.5", inp) is False
    assert near_main("hockey", "Over 4.5", inp) is None


def test_basketball_quarters_follow_the_bookmaker_lines():
    from edge.basketball_day import match_from_lines
    v = lambda line, o=1.91, u=1.91: [{"value": f"Over {line}", "odd": str(o)}, {"value": f"Under {line}", "odd": str(u)}]
    bets = {"Over/Under": v(229.5), "Asian Handicap": [{"value": "Home -9.5", "odd": "1.91"}, {"value": "Away -9.5", "odd": "1.91"}],
            "Over/Under 1st Half": v(115.5), "Over/Under 3rd Qtr": v(60.5)}
    bm, inputs = match_from_lines(bets)
    assert bm.expected_total("q3") == pytest.approx(60.5, abs=0.2)          # Pinnacle's own 3rd-quarter line
    assert bm.expected_total("q4") == pytest.approx(229.5 - 115.5 - 60.5, abs=0.3)
    assert bm.total_over(59.5, "q3") > 0.5                                   # under 59.5 is not a 61% shot


def test_worldwide_football_prices_and_guides():
    from edge.football_api import market_prices
    from edge.quotes import guide_quote
    odds = [{"bookmakers": [
        {"name": "Bet365", "bets": [
            {"name": "Match Winner", "values": [{"value": "Home", "odd": "2.20"}, {"value": "Draw", "odd": "2.80"}, {"value": "Away", "odd": "3.30"}]},
            {"name": "Goals Over/Under", "values": [{"value": "Over 2.5", "odd": "2.62"}, {"value": "Under 2.5", "odd": "1.44"}]}]},
        {"name": "1xBet", "bets": [
            {"name": "Match Winner", "values": [{"value": "Home", "odd": "2.30"}, {"value": "Draw", "odd": "2.90"}, {"value": "Away", "odd": "3.20"}]},
            {"name": "Goals Over/Under", "values": [{"value": "Over 2.5", "odd": "2.70"}, {"value": "Under 2.5", "odd": "1.42"}]}]}]}]
    p = market_prices(odds)
    assert p["AvgD"] == pytest.approx(2.85) and p["books"] == 2
    from edge.quotes import book_quotes
    q = {"1xBet": book_quotes(odds)}
    assert guide_quote("football", "Draw", q) == 2.90
    assert guide_quote("football", "Under 2.5", q) == 1.42
    assert guide_quote("football", "Home or Over 2.5", q) is None


def test_apisports_needs_dedicated_relay(monkeypatch, tmp_path):
    """Nothing is sent to API-Sports unless the dedicated relay is set."""
    import edge.data.apisports as api
    import edge.data.http as http
    monkeypatch.setattr(http, "CACHE_DIR", tmp_path)
    monkeypatch.delenv("APISPORTS_PROXY", raising=False)
    monkeypatch.delenv("EDGE_APISPORTS_DIRECT", raising=False)
    sent = []
    monkeypatch.setattr(api, "fetch", lambda *a, **k: sent.append(a) or b"{}")
    with pytest.raises(api.ApiError, match="dedicated relay"):
        api.get("basketball", "games", date="2027-01-02")
    assert not sent
    monkeypatch.setenv("APISPORTS_PROXY", "http://127.0.0.1:8888")
    monkeypatch.setattr(api, "fetch", lambda *a, **k: sent.append(k["opener"]) or b'{"response": [1]}')
    assert api.get("basketball", "games", date="2027-01-02") == [1]
    assert sent and sent[0] is not None
