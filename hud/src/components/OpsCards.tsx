import type { HudMessage, WeatherData } from "../lib/protocol";
import { CalendarIcon, KeyIcon, MailIcon, SunIcon } from "./Icons";

type Act = (msg: HudMessage) => void;

interface BriefEvent { title: string; start: string; all_day: boolean }
export interface BriefData {
  date: string;
  greeting: string;
  location: string;
  located: boolean;
  weather: WeatherData | null;
  events: BriefEvent[];
  more: number;
  unread: number | null;
  auth_needed: boolean;
}

export interface SummaryData {
  day: string;
  label?: string;
  recap: string;
  counts: Record<string, number>;
  file: string;
  source: string;
}

const timeFmt = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });

function MoonIcon() {
  return (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden>
      <path d="M13.2 9.6A5.5 5.5 0 0 1 6.4 2.8a5.5 5.5 0 1 0 6.8 6.8Z" />
    </svg>
  );
}

function Head({ icon, label, note }: { icon: React.ReactNode; label: string; note?: React.ReactNode }) {
  return (
    <div className="card-head">
      <span className="card-icon">{icon}</span>
      <span>{label}</span>
      {note && <span className="card-note">{note}</span>}
    </div>
  );
}

export function BriefCard({ data, act }: { data: BriefData; act: Act }) {
  const w = data.weather;
  return (
    <div className="card brief">
      <Head icon={<SunIcon />} label="Brief" note={data.date} />
      <div className="brief-hero">
        {w ? (
          <>
            <div className="temp mono">{w.temperature}°</div>
            <div className="brief-hero-text">
              <div className="cond">{w.conditions}</div>
              <div className="sub mono">
                H {w.high}° · L {w.low}° · {data.location}
              </div>
            </div>
          </>
        ) : (
          <div className="sub">Weather unavailable · {data.location}</div>
        )}
      </div>
      {w && (
        <div className="brief-rain" data-umbrella={w.umbrella || undefined}>
          {w.rain_chance >= 30 ? (
            <>
              <span className="mono">{w.rain_chance}%</span> chance of rain
              {w.rain_time ? ` around ${w.rain_time}` : ""}
              {w.umbrella ? ". Carry an umbrella." : "."}
            </>
          ) : (
            "Rain unlikely today."
          )}
        </div>
      )}

      {!data.auth_needed && (
        <div className="brief-rows">
          <div className="brief-row">
            <span className="brief-icon"><CalendarIcon /></span>
            {data.events.length === 0 ? (
              <span className="what dim">No more meetings today</span>
            ) : (
              <span className="brief-events">
                {data.events.map((e, i) => (
                  <span key={i} className="brief-event">
                    <span className="mono when">{e.all_day ? "All day" : timeFmt.format(new Date(e.start))}</span>
                    <span className="what">{e.title}</span>
                  </span>
                ))}
                {data.more > 0 && <span className="dim">+{data.more} more</span>}
              </span>
            )}
          </div>
          {data.unread !== null && (
            <div className="brief-row">
              <span className="brief-icon"><MailIcon /></span>
              <span className="what">
                <span className="mono">{data.unread.toLocaleString()}</span> unread in your inbox
              </span>
            </div>
          )}
        </div>
      )}

      {data.auth_needed && (
        <div className="brief-auth">
          <span className="sub">Google needs you to sign in again; calendar and mail are left out.</span>
          <button className="btn primary" onClick={() => act({ type: "google.auth" })}>
            <KeyIcon />
            Connect Google
          </button>
        </div>
      )}
    </div>
  );
}

const STAT_LABELS: [string, string, string][] = [
  ["meeting booked", "meeting booked", "meetings booked"],
  ["email digest", "digest", "digests"],
  ["questions", "question", "questions"],
  ["morning brief", "brief", "briefs"],
];

export function SummaryCard({ data }: { data: SummaryData }) {
  const stats = STAT_LABELS.filter(([k]) => data.counts[k]).map(([k, one, many]) => ({
    n: data.counts[k],
    label: data.counts[k] === 1 ? one : many,
  }));
  const name = data.file.split(/[\\/]/).slice(-2).join("/");
  return (
    <div className="card summary">
      <Head icon={<MoonIcon />} label="Day summary" note={data.label ?? data.day} />
      <p className="summary-recap">{data.recap}</p>
      {stats.length > 0 && (
        <div className="summary-stats">
          {stats.map((s) => (
            <span key={s.label} className="stat">
              <span className="mono">{s.n}</span> {s.label}
            </span>
          ))}
        </div>
      )}
      <div className="fine mono" title={data.file}>
        Saved to {name} · {data.source === "rules" ? "written on this laptop" : `recap by ${data.source}`}
      </div>
    </div>
  );
}
