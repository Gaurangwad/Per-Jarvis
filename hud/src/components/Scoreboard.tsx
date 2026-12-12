import type { CricketMatch } from "../lib/protocol";

/**
 * The floodlit scoreboard: the followed team's match, under the header.
 * Live: both scores (the batting side lit), who's at the crease, and the state
 * of play. A wicket or a milestone takes over the bottom line for a few seconds
 * and the board flares once, like the lights catching it (a rare moment, so it
 * may animate; reduced motion keeps it still).
 */
export function Scoreboard({
  match,
  team,
  moment,
  flare,
}: {
  match: CricketMatch;
  team: string;
  moment: string | null;
  flare: number;
}) {
  const teams = [...match.teams].sort((a, b) => (a.name === team ? -1 : b.name === team ? 1 : 0));
  const live = match.state === "in";
  const when =
    match.state === "pre" && match.start
      ? `Starts ${new Date(match.start).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`
      : null;
  const line = moment ?? (match.status || when || "");
  return (
    <div className="scoreboard" data-state={match.state} role="status" aria-live="polite">
      {flare > 0 && <span className="scoreboard-flare" key={flare} aria-hidden />}
      <div className="scoreboard-top">
        <span className="scoreboard-tag">
          {live && <span className="live-dot" aria-hidden />}
          {live ? "Live" : match.state === "pre" ? "Today" : "Result"}
          <span className="scoreboard-title"> · {match.title}</span>
        </span>
        <span className="scoreboard-teams mono">
          {teams.map((t, i) => (
            <span key={t.abbr} className="side" data-batting={t.batting || undefined}>
              {i > 0 && <span className="vs">v</span>}
              <b>{t.abbr}</b>
              {t.score && <span className="runs">{t.score.replace(" ov)", ")")}</span>}
            </span>
          ))}
        </span>
      </div>
      {(live && match.batters?.length) || line ? (
        <div className="scoreboard-bottom">
          {live && !moment && match.batters?.length ? (
            <span className="batters mono">
              {match.batters.map((b) => `${b.name.split(" ").pop()} ${b.runs}* (${b.balls})`).join(" · ")}
            </span>
          ) : null}
          {line && <span className="scoreboard-line" data-moment={moment ? true : undefined} key={line}>{line}</span>}
        </div>
      ) : null}
    </div>
  );
}
