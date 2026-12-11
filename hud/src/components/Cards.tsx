import { useState } from "react";
import type { Card, HudMessage, Source, WeatherData } from "../lib/protocol";
import { openExternal } from "../lib/tauri";

export function SourceChips({ sources }: { sources: Source[] }) {
  if (!sources.length) return null;
  return (
    <div className="chips">
      {sources.slice(0, 6).map((s) => (
        <button key={s.url} className="chip" title={s.url} onClick={() => openExternal(s.url)}>
          {hostname(s.url)}
        </button>
      ))}
    </div>
  );
}

function hostname(url: string) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

function WeatherCard({ data }: { data: WeatherData }) {
  return (
    <div className="card weather">
      <div className="temp mono">{data.temperature}°</div>
      <div className="cond">{data.conditions}</div>
      <div className="sub">
        {data.location} · <span className="mono">H {data.high}° L {data.low}°</span> · feels{" "}
        <span className="mono">{data.feels_like}°</span>
      </div>
      <div className="rain">
        {data.rain_chance > 0 ? (
          <>
            <span className="mono">{data.rain_chance}%</span> chance of rain
            {data.rain_time ? ` around ${data.rain_time}` : ""}
            {data.umbrella ? ", carry an umbrella." : "."}
          </>
        ) : (
          "No rain expected today."
        )}
      </div>
    </div>
  );
}

// ---------- Mail + calendar cards ----------

interface CalEvent { title: string; start: string; end: string; all_day: boolean; link: string | null }
interface Slot { start: string; end: string; label: string }
interface DigestLine { line: string; id: string }
interface Digest { total: number; hours: number; summarizer: string; groups: Record<"needs_reply" | "fyi" | "promotions", DigestLine[]> }

const timeFmt = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
const dayFmt = new Intl.DateTimeFormat(undefined, { weekday: "short", day: "numeric", month: "short" });

function dayLabel(iso: string) {
  const d = new Date(iso);
  const today = new Date();
  const tomorrow = new Date(today.getTime() + 86_400_000);
  if (d.toDateString() === today.toDateString()) return "Today";
  if (d.toDateString() === tomorrow.toDateString()) return "Tomorrow";
  return dayFmt.format(d);
}

function MeetingsCard({ events }: { events: CalEvent[] }) {
  if (!events.length) return <div className="card"><div className="sub">Nothing on the calendar.</div></div>;
  let lastDay = "";
  return (
    <div className="card list">
      {events.map((e, i) => {
        const day = dayLabel(e.start);
        const header = day !== lastDay ? <div className="list-day">{(lastDay = day)}</div> : null;
        return (
          <div key={i}>
            {header}
            <div className="list-row">
              <span className="mono when">{e.all_day ? "All day" : timeFmt.format(new Date(e.start))}</span>
              <span className="what">{e.title}</span>
              {e.link && (
                <button className="chip" onClick={() => openExternal(e.link!)}>
                  Join
                </button>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

const GROUPS: [keyof Digest["groups"], string][] = [
  ["needs_reply", "Needs a reply"],
  ["fyi", "FYI"],
  ["promotions", "Promotions"],
];

function DigestCard({ d }: { d: Digest }) {
  return (
    <div className="card list">
      <div className="list-head">
        <span className="mono">{d.total}</span> unread · last {d.hours} h
        <span className="sub"> · {d.summarizer === "model" ? "summarised on this laptop" : "grouped by rules"}</span>
      </div>
      {GROUPS.map(([key, title]) =>
        d.groups[key].length ? (
          <div key={key} className={`group group-${key}`}>
            <div className="list-day">
              {title} <span className="mono">{d.groups[key].length}</span>
            </div>
            {d.groups[key].slice(0, key === "promotions" ? 3 : 8).map((x) => (
              <div key={x.id} className="list-row">
                <span className="what">{x.line}</span>
              </div>
            ))}
          </div>
        ) : null,
      )}
    </div>
  );
}

function EmailCard({ data }: { data: { from: string; subject: string; summary: string } }) {
  return (
    <div className="card">
      <div className="sub">{data.from}</div>
      <div className="cond">{data.subject}</div>
    </div>
  );
}

function SlotsCard({ data, act }: { data: { proposal: string; person: string; minutes: number; options: Slot[] }; act: Act }) {
  return (
    <div className="card">
      <div className="sub">
        {data.minutes} min with {data.person} · pick a time
      </div>
      <div className="row actions">
        {data.options.map((o, i) => (
          <button key={o.start} className="btn" onClick={() => act({ type: "booking.choose", proposal: data.proposal, index: i })}>
            <span className="mono">{i + 1}</span> {o.label}
          </button>
        ))}
      </div>
    </div>
  );
}

function InviteCard({ data, act }: { data: { proposal: string; title: string; person: string; email: string; label: string }; act: Act }) {
  const [sent, setSent] = useState(false);
  return (
    <div className="card invite">
      <div className="cond">{data.title}</div>
      <div className="sub">
        <span className="mono">{data.label}</span> · {data.person} ({data.email}) will get an invite with a Meet link
      </div>
      <div className="row actions">
        <button
          className="btn primary"
          disabled={sent}
          onClick={() => {
            setSent(true);
            act({ type: "booking.confirm", proposal: data.proposal });
          }}
        >
          Confirm booking
        </button>
        <button className="btn" disabled={sent} onClick={() => act({ type: "booking.cancel", proposal: data.proposal })}>
          Cancel
        </button>
      </div>
    </div>
  );
}

function BookedCard({ data }: { data: { title: string; label: string; person: string; link?: string; html_link?: string } }) {
  return (
    <div className="card booked">
      <div className="cond">Booked: {data.title}</div>
      <div className="sub">
        <span className="mono">{data.label}</span> · with {data.person}
      </div>
      <div className="row actions">
        {data.link && <button className="chip" onClick={() => openExternal(data.link!)}>Meet link</button>}
        {data.html_link && <button className="chip" onClick={() => openExternal(data.html_link!)}>Open in Calendar</button>}
      </div>
    </div>
  );
}

function DraftCard({ data }: { data: { person: string; email: string; text: string } }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="card">
      <div className="sub">
        {data.person}'s calendar is private. Here's a message with your free slots to send yourself:
      </div>
      <p className="draft">{data.text}</p>
      <div className="row actions">
        <button
          className="btn"
          onClick={async () => {
            await navigator.clipboard.writeText(data.text);
            setCopied(true);
          }}
        >
          {copied ? "Copied" : "Copy message"}
        </button>
      </div>
    </div>
  );
}

function GoogleAuthCard({ data, act }: { data: { message: string }; act: Act }) {
  return (
    <div className="card">
      <div className="sub">{data.message}</div>
      <div className="row actions">
        <button className="btn primary" onClick={() => act({ type: "google.auth" })}>
          Connect Google
        </button>
      </div>
    </div>
  );
}

type Act = (msg: HudMessage) => void;

export function Cards({ cards, act }: { cards: Card[]; act: Act }) {
  if (!cards.length) return null;
  return (
    <div className="cards">
      {cards.map((c, i) => {
        const d = c.data as never;
        switch (c.kind) {
          case "weather": return <WeatherCard key={i} data={d} />;
          case "meetings": return <MeetingsCard key={i} events={(c.data as { events: CalEvent[] }).events} />;
          case "digest": return <DigestCard key={i} d={d} />;
          case "email": return <EmailCard key={i} data={d} />;
          case "slots": return <SlotsCard key={i} data={d} act={act} />;
          case "invite": return <InviteCard key={i} data={d} act={act} />;
          case "booked": return <BookedCard key={i} data={d} />;
          case "draft": return <DraftCard key={i} data={d} />;
          case "google_auth": return <GoogleAuthCard key={i} data={d} act={act} />;
          default: return null;
        }
      })}
    </div>
  );
}
