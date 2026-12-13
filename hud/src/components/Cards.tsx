import { useState, type ReactNode } from "react";
import type { Card, HogData, HudMessage, Source, WeatherData } from "../lib/protocol";
import { openExternal } from "../lib/tauri";
import { CalendarIcon, ChipIcon, DrawnCheck, KeyIcon, LinkIcon, MailIcon, SunIcon, VideoIcon } from "./Icons";
import { BriefCard, SummaryCard } from "./OpsCards";

type Act = (msg: HudMessage) => void;

export function SourceChips({ sources }: { sources: Source[] }) {
  if (!sources.length) return null;
  return (
    <div className="chips">
      {sources.slice(0, 6).map((s) => (
        <button key={s.url} className="chip" title={s.url} onClick={() => openExternal(s.url)}>
          <LinkIcon />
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

/** Eyebrow shared by every card: icon, label, optional right-side note. */
function CardHead({ icon, label, note }: { icon: ReactNode; label: string; note?: ReactNode }) {
  return (
    <div className="card-head">
      <span className="card-icon">{icon}</span>
      <span>{label}</span>
      {note && <span className="card-note">{note}</span>}
    </div>
  );
}

function WeatherCard({ data }: { data: WeatherData }) {
  return (
    <div className="card weather">
      <CardHead icon={<SunIcon />} label="Weather" note={data.location} />
      <div className="weather-body">
        <div className="temp mono">{data.temperature}°</div>
        <div>
          <div className="cond">{data.conditions}</div>
          <div className="sub mono">
            H {data.high}° · L {data.low}° · feels {data.feels_like}°
          </div>
        </div>
      </div>
      <div className="rain">
        {data.rain_chance > 0 ? (
          <>
            <span className="mono">{data.rain_chance}%</span> chance of rain
            {data.rain_time ? ` around ${data.rain_time}` : ""}
            {data.umbrella ? ". Carry an umbrella." : "."}
          </>
        ) : (
          "No rain expected today."
        )}
      </div>
    </div>
  );
}

// ---------- Mail + calendar ----------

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

/** "Mon 14 Dec, 1:00–1:30 pm" → ["Mon 14 Dec", "1:00–1:30 pm"] */
function splitLabel(label: string): [string, string] {
  const i = label.indexOf(", ");
  return i < 0 ? [label, ""] : [label.slice(0, i), label.slice(i + 2)];
}

function MeetingsCard({ events }: { events: CalEvent[] }) {
  const days: [string, CalEvent[]][] = [];
  for (const e of events) {
    const d = dayLabel(e.start);
    const last = days[days.length - 1];
    if (last && last[0] === d) last[1].push(e);
    else days.push([d, [e]]);
  }
  return (
    <div className="card">
      <CardHead icon={<CalendarIcon />} label="Calendar" note={events.length ? `${events.length} upcoming` : undefined} />
      {!events.length && <div className="empty-note">Nothing on the calendar. Clear skies.</div>}
      {days.map(([day, evs]) => (
        <div key={day} className="group">
          <div className="group-title">{day}</div>
          {evs.map((e, i) => (
            <div key={i} className="list-row">
              <span className="mono when">{e.all_day ? "All day" : timeFmt.format(new Date(e.start))}</span>
              <span className="what">{e.title}</span>
              {e.link && (
                <button className="chip join" onClick={() => openExternal(e.link!)}>
                  <VideoIcon />
                  Join
                </button>
              )}
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

interface PrepPerson {
  name: string;
  email: string;
  last: { subject: string; date: string; snippet: string; from_me: boolean } | null;
}
interface Prep {
  title: string;
  start: string;
  link?: string | null;
  location?: string | null;
  people: PrepPerson[];
  more: number;
}

/** Ten minutes before a meeting: who's coming, and where you left off with each of them. */
function PrepCard({ d }: { d: Prep }) {
  const mins = Math.max(0, Math.round((new Date(d.start).getTime() - Date.now()) / 60000));
  return (
    <div className="card prep">
      <CardHead icon={<CalendarIcon />} label="Meeting prep" note={`${timeFmt.format(new Date(d.start))} · in ${mins} min`} />
      <div className="prep-title">{d.title}</div>
      {d.people.map((p) => (
        <div key={p.email} className="prep-person">
          <div className="prep-name">
            {p.name} <span className="prep-email mono">{p.email}</span>
          </div>
          {p.last ? (
            <div className="prep-last">
              <span className="prep-dir">{p.last.from_me ? "You wrote" : "They wrote"}</span> “{p.last.subject}”
              <div className="prep-snippet">{p.last.snippet}</div>
            </div>
          ) : (
            <div className="prep-last dim">No recent email together.</div>
          )}
        </div>
      ))}
      {d.more > 0 && <div className="empty-note">and {d.more} more</div>}
      {d.link && (
        <div className="row">
          <button className="chip join" onClick={() => openExternal(d.link!)}>
            <VideoIcon />
            Join
          </button>
        </div>
      )}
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
    <div className="card">
      <CardHead
        icon={<MailIcon />}
        label="Inbox"
        note={
          <>
            <span className="mono">{d.total}</span> unread · {d.hours} h
          </>
        }
      />
      {d.total === 0 && <div className="empty-note">Inbox zero, or near enough.</div>}
      {GROUPS.map(([key, title]) =>
        d.groups[key].length ? (
          <div key={key} className={`group group-${key}`}>
            <div className="group-title">
              {title} <span className="count mono">{d.groups[key].length}</span>
            </div>
            {d.groups[key].slice(0, key === "promotions" ? 3 : 8).map((x) => (
              <div key={x.id} className="list-row">
                <span className="what">{x.line}</span>
              </div>
            ))}
          </div>
        ) : null,
      )}
      <div className="fine">{d.summarizer === "model" ? "Summarised on this laptop" : "Grouped on this laptop"}</div>
    </div>
  );
}

function EmailCard({ data }: { data: { from: string; subject: string } }) {
  return (
    <div className="card">
      <CardHead icon={<MailIcon />} label="Email" note={data.from} />
      <div className="title">{data.subject}</div>
    </div>
  );
}

function SlotsCard({ data, act }: { data: { proposal: string; person: string; minutes: number; options: Slot[] }; act: Act }) {
  const [picked, setPicked] = useState<number | null>(null);
  return (
    <div className="card">
      <CardHead icon={<CalendarIcon />} label={`${data.minutes} min with ${data.person}`} note="Pick a time" />
      <div className="slot-grid">
        {data.options.map((o, i) => {
          const [day, time] = splitLabel(o.label);
          return (
            <button
              key={o.start}
              className="slot-tile"
              aria-pressed={picked === i}
              onClick={() => {
                setPicked(i);
                act({ type: "booking.choose", proposal: data.proposal, index: i });
              }}
            >
              <span className="slot-num mono">{i + 1}</span>
              <span className="slot-day">{day}</span>
              <span className="slot-time mono">{time}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

function InviteCard({ data, act }: { data: { proposal: string; title: string; person: string; email: string; label: string; booked?: boolean }; act: Act }) {
  const [pending, setState] = useState<"ready" | "booking" | "cancelled">("ready");
  const state = data.booked ? "booked" : pending;
  const [day, time] = splitLabel(data.label);
  return (
    <div className="card invite" data-state={state}>
      <CardHead icon={<CalendarIcon />} label="Invite" note={state === "booked" ? "Booked" : state === "cancelled" ? "Cancelled" : "Not booked yet"} />
      <div className="title">{data.title}</div>
      <div className="when-line">
        <span>{day}</span>
        <span className="mono">{time}</span>
      </div>
      <div className="sub">
        {data.person} · {data.email} · Google Meet link included
      </div>
      <div className="actions">
        <button
          className="btn primary"
          disabled={state !== "ready"}
          onClick={() => {
            setState("booking");
            act({ type: "booking.confirm", proposal: data.proposal });
          }}
        >
          {/* Keyed so the label swap crossfades with a short blur instead of snapping. */}
          <span key={state} className="swap">
            {state === "booked" ? "Booked" : state === "booking" ? "Booking…" : "Confirm booking"}
          </span>
        </button>
        <button
          className="btn"
          disabled={state !== "ready"}
          onClick={() => {
            setState("cancelled");
            act({ type: "booking.cancel", proposal: data.proposal });
          }}
        >
          Cancel
        </button>
      </div>
    </div>
  );
}

/** The laptop ran hot or memory filled: who did it, and (only if you say so) close it. */
function HogCard({ data, act }: { data: HogData; act: Act }) {
  const [state, setState] = useState<"ready" | "closing" | "left">("ready");
  const pct = Math.max(0, Math.min(100, data.mem_pct));
  return (
    <div className="card hog" data-state={state}>
      <CardHead
        icon={<ChipIcon />}
        label="Laptop check"
        note={data.cpu_total !== undefined ? `CPU ${data.cpu_total}% · RAM ${data.mem_pct}%` : `RAM ${data.mem_pct}%`}
      />
      <div className="title">{data.app}</div>
      <div className="hog-stats mono">
        <span>{data.mem}</span>
        {data.cpu > 0 && <span>{data.cpu}% CPU</span>}
        {data.tabs && data.tabs > 1 ? <span>{data.tabs} tabs</span> : null}
      </div>
      <div className="hog-meter" aria-label={`Memory ${pct}% used`}>
        <span style={{ transform: `scaleX(${pct / 100})` }} data-high={pct >= 90 || undefined} />
      </div>
      <div className="sub">{data.text}</div>
      {data.offer && (
        <div className="actions">
          <button
            className="btn primary"
            disabled={state !== "ready"}
            onClick={() => {
              setState("closing");
              act({ type: "hog.close", offer: data.offer! });
            }}
          >
            <span key={state} className="swap">{state === "closing" ? "Closing…" : `Close ${data.app}`}</span>
          </button>
          <button
            className="btn"
            disabled={state !== "ready"}
            onClick={() => {
              setState("left");
              act({ type: "hog.dismiss", offer: data.offer! });
            }}
          >
            Leave it
          </button>
        </div>
      )}
    </div>
  );
}

function BookedCard({ data }: { data: { title: string; label: string; person: string; link?: string; html_link?: string } }) {
  const [day, time] = splitLabel(data.label);
  return (
    <div className="card booked">
      <div className="booked-row">
        <DrawnCheck />
        <div>
          <div className="title">Booked · {data.title}</div>
          <div className="sub">
            {day} · <span className="mono">{time}</span> · invite sent to {data.person}
          </div>
        </div>
      </div>
      <div className="actions">
        {data.link && (
          <button className="chip" onClick={() => openExternal(data.link!)}>
            <VideoIcon />
            Meet link
          </button>
        )}
        {data.html_link && (
          <button className="chip" onClick={() => openExternal(data.html_link!)}>
            <CalendarIcon />
            Open in Calendar
          </button>
        )}
      </div>
    </div>
  );
}

function DraftCard({ data }: { data: { person: string; email: string; text: string } }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="card">
      <CardHead icon={<MailIcon />} label="Draft to send yourself" note={`${data.person}'s calendar is private`} />
      <p className="draft">{data.text}</p>
      <div className="actions">
        <button
          className="btn"
          onClick={async () => {
            await navigator.clipboard.writeText(data.text);
            setCopied(true);
          }}
        >
          <span key={String(copied)} className="swap">
            {copied ? "Copied" : "Copy message"}
          </span>
        </button>
      </div>
    </div>
  );
}

function GoogleAuthCard({ data, act }: { data: { message: string }; act: Act }) {
  return (
    <div className="card">
      <CardHead icon={<KeyIcon />} label="Google" />
      <div className="sub">{data.message}</div>
      <div className="actions">
        <button className="btn primary" onClick={() => act({ type: "google.auth" })}>
          Connect Google
        </button>
      </div>
    </div>
  );
}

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
          case "brief": return <BriefCard key={i} data={d} act={act} />;
          case "summary": return <SummaryCard key={i} data={d} />;
          case "prep": return <PrepCard key={i} d={d as unknown as Prep} />;
          case "hog": return <HogCard key={i} data={d} act={act} />;
          default: return null;
        }
      })}
    </div>
  );
}
