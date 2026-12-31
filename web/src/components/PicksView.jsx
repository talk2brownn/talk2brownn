import { useState } from 'react';
import { SPORTS, kickoffParts } from '../lib/data.js';
import { pct } from '../lib/value.js';

const naira = (x) => `₦${Math.round(x).toLocaleString('en-NG')}`;
const icon = (sport) => SPORTS.find((s) => s.id === sport)?.icon ?? '';
const oneIn = (x) => (x == null ? '–' : x < 10 ? x.toFixed(1) : Math.round(x).toLocaleString('en-NG'));

export default function PicksView({ picks, stake, onSave }) {
  if (!picks) {
    return <p className="empty">Today's slips are not ready yet. They are built with each morning's prices.</p>;
  }
  const { slips, mega, singles, draws } = picks;
  return (
    <div className="picks">
      <section className="card note">
        <h2>Today's slips</h2>
        <p className="small">
          Built every morning from the sharpest prices available, choosing the legs with the best chance of all
          winning. The big number is an <strong>estimated SportyBet price</strong>. Under it, where available, is{' '}
          <strong>1xBet's real price</strong> for the same line: PariPesa runs on 1xBet's platform, so its lines are
          usually close. You also see the sharp main line each pick was built from, and when. Lines move during
          the day, so compare before you book. If a bookmaker pays the <strong>value at</strong> price or more, that
          leg is also good value. No slip is sure: the real chance is on every card.
        </p>
      </section>

      <h2 className="section-title">Safest slips</h2>
      <div className="rungs">
        {slips.map((s) => <SlipCard key={s.title} slip={s} stake={stake} onSave={onSave} />)}
      </div>

      <h2 className="section-title">30-game slip</h2>
      <SlipCard slip={mega} stake={stake} onSave={onSave} />

      <h2 className="section-title">Safest singles</h2>
      <section className="card">
        <p className="muted small">The likeliest single bets today, one per game.</p>
        <ul className="pick-list">
          {singles.map((l) => <Leg key={`${l.match}|${l.market}`} leg={l} />)}
        </ul>
      </section>

      {draws && <DrawsSection draws={draws} stake={stake} onSave={onSave} />}
    </div>
  );
}

function Leg({ leg }) {
  const { time } = kickoffParts(leg.kickoff);
  return (
    <li className="pick">
      <div className="pick-main">
        <span className="pick-match">
          <span aria-hidden>{icon(leg.sport)}</span> {leg.match}
        </span>
        <span className="pick-market">{leg.market}</span>
        <span className="muted small">{time} · {leg.league}</span>
      </div>
      <div className="pick-nums">
        <span className="pick-odds" title="Estimated SportyBet price">{leg.est_odds.toFixed(2)}</span>
        <span className="small">{pct(leg.probability)} chance</span>
        <span className="need small">value at {leg.min_odds.toFixed(2)}+</span>
      </div>
      {(leg.source || leg.guide_odds) && (
        <div className="pick-source small">
          {leg.guide_odds && (
            <span className={leg.guide_value ? 'guide is-value' : 'guide'}>
              {leg.guide_book} {leg.guide_odds.toFixed(2)} <span className="muted">(PariPesa guide)</span>
              {leg.guide_value && <strong> · value</strong>}
            </span>
          )}
          {leg.source && <span className="muted">{leg.source}</span>}
        </div>
      )}
    </li>
  );
}

function SlipCard({ slip, stake, onSave }) {
  const [copied, setCopied] = useState(false);
  const [open, setOpen] = useState(false);
  const empty = !slip.legs.length;
  const shown = open ? slip.legs : slip.legs.slice(0, 6);

  const copy = async () => {
    const lines = slip.legs.map((l, i) => `${i + 1}. ${l.match}: ${l.market} @ ${l.est_odds.toFixed(2)}`);
    lines.push(`Total about ${slip.est_total_odds.toFixed(2)} odds`);
    try {
      await navigator.clipboard.writeText(lines.join('\n'));
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };

  const save = () =>
    onSave(slip.title, {
      totalOdds: slip.est_total_odds,
      winProbability: slip.chance,
      legs: slip.legs.map((l) => ({ match: l.match, market: l.market, odds: l.est_odds, probability: l.probability, sport: l.sport })),
    });

  return (
    <article className={`card rung${empty ? ' empty-rung' : ''}`}>
      <header className="rung-head">
        <h3>{slip.title}</h3>
        {!empty && <span className="odds">{slip.est_total_odds.toFixed(2)}</span>}
      </header>
      {empty ? (
        <p className="muted small">Not enough suitable games today to build this slip.</p>
      ) : (
        <>
          <dl className="stats">
            <div><dt>Legs</dt><dd>{slip.legs.length}</dd></div>
            <div><dt>Wins about</dt><dd>1 in {oneIn(slip.one_in)}</dd></div>
            <div><dt>{naira(stake)} pays</dt><dd>{naira(stake * slip.est_total_odds)}</dd></div>
          </dl>
          <ul className="pick-list">
            {shown.map((l) => <Leg key={`${l.match}|${l.market}`} leg={l} />)}
          </ul>
          {slip.legs.length > 6 && (
            <button className="link" onClick={() => setOpen(!open)}>
              {open ? 'Show fewer legs' : `Show all ${slip.legs.length} legs`}
            </button>
          )}
          <div className="row">
            <button onClick={copy}>{copied ? 'Copied' : 'Copy slip'}</button>
            <button className="secondary" onClick={save}>Save to record</button>
          </div>
        </>
      )}
    </article>
  );
}

function DrawsSection({ draws, stake, onSave }) {
  const r = draws.report || {};
  return (
    <>
      <h2 className="section-title">Draws of the day</h2>
      <section className="card">
        <p className="muted small">
          Football matches ranked by our draw model: the market's draw price corrected by how evenly matched the
          teams are, how many goals are expected, and how often the league and both teams draw.
        </p>
        <ul className="pick-list">
          {draws.picks.map((d) => (
            <li className="pick" key={d.match_id}>
              <div className="pick-main">
                <span className="pick-match">⚽ {d.home} vs {d.away}</span>
                <span className="pick-market">Draw (X)</span>
                <span className="muted small">{kickoffParts(d.kickoff).time} · {d.league}</span>
              </div>
              <div className="pick-nums">
                <span className="pick-odds">{d.est_odds.toFixed(2)}</span>
                <span className="small">{pct(d.p_draw)} chance</span>
                <span className="need small">value at {d.min_odds.toFixed(2)}+</span>
              </div>
            </li>
          ))}
        </ul>
      </section>
      <div className="rungs">
        {draws.combos.map((c) => (
          <SlipCard
            key={c.title}
            stake={stake}
            onSave={onSave}
            slip={{
              title: c.title, est_total_odds: c.est_total_odds, chance: c.chance, one_in: c.one_in,
              legs: c.legs.map((d) => ({
                sport: 'football', match: `${d.home} vs ${d.away}`, market: 'Draw (X)', league: d.league,
                kickoff: d.kickoff, probability: d.p_draw, est_odds: d.est_odds, min_odds: d.min_odds,
              })),
            }}
          />
        ))}
      </div>
      {r.test_matches && (
        <section className="card">
          <h3>How the draw model has done</h3>
          <p className="small">
            Tested on {r.test_matches.toLocaleString('en-NG')} matches it never saw (seasons {r.test_seasons.map((x) => `20${x.slice(0, 2)}/${x.slice(2)}`).join(', ')}):
          </p>
          <dl className="stats">
            <div><dt>Daily top draw hit</dt><dd>{pct(r.daily_top_pick_hit_rate)}</dd></div>
            <div><dt>Average match</dt><dd>{pct(r.draw_rate)}</dd></div>
            <div><dt>Avg odds of top draw</dt><dd>{r.daily_top_pick_avg_odds}</dd></div>
            <div><dt>Return backing it</dt><dd className={r.daily_top_pick_roi_at_avg_odds >= 0 ? 'pos' : 'neg'}>{pct(r.daily_top_pick_roi_at_avg_odds, true)}</dd></div>
          </dl>
          <p className="muted small">
            It picks likelier draws than average, but bookmakers price draws well: backing the top draw every day at
            average odds was close to break-even, not a sure profit.
          </p>
        </section>
      )}
    </>
  );
}
