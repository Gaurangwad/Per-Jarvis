import type { DeepPartial, NotifyChannel, NotifyStatus, Settings } from "../lib/protocol";

const CHANNELS: { id: NotifyChannel; label: string; title: string }[] = [
  { id: "auto", label: "Auto", title: "Telegram, and ntfy only if Telegram fails" },
  { id: "telegram", label: "Telegram", title: "Telegram only" },
  { id: "ntfy", label: "ntfy", title: "ntfy only" },
  { id: "both", label: "Both", title: "Send every push to both" },
  { id: "off", label: "Off", title: "No phone pushes" },
];

const CATEGORIES: { id: "brief" | "summary" | "booked" | "digest" | "account" | "prep"; label: string }[] = [
  { id: "brief", label: "Morning brief" },
  { id: "summary", label: "Day summary" },
  { id: "booked", label: "Meeting booked" },
  { id: "digest", label: "Mail digest" },
  { id: "account", label: "Sign-in expired" },
  { id: "prep", label: "Meeting in 10 min" },
];

interface Props {
  settings: Settings;
  status: NotifyStatus;
  update: (patch: DeepPartial<Settings>) => void;
  runJob: (job: "brief" | "summary") => void;
  testPush: () => void;
}

/** Phase 5: phone pushes, the 10:00 brief and the 21:00 summary. */
export function DailySettings({ settings, status, update, runJob, testPush }: Props) {
  const n = settings.notify ?? { channel: "auto" };
  const b = settings.behaviour as Settings["behaviour"] & {
    morning_brief?: string;
    nightly_summary?: string;
    brief_enabled?: boolean;
    brief_spoken?: boolean;
    summary_enabled?: boolean;
    meeting_prep?: boolean;
    meeting_prep_spoken?: boolean;
  };
  const anyChannel = status.telegram || status.ntfy;
  const briefOn = b.brief_enabled !== false;
  const summaryOn = b.summary_enabled !== false;
  const prepOn = b.meeting_prep !== false;

  return (
    <div className="settings daily-settings">
      <h3>Phone</h3>
      <div className="row push-status mono">
        <span data-on={status.telegram || undefined}>{status.telegram ? "●" : "○"} Telegram</span>
        <span data-on={status.ntfy || undefined}>{status.ntfy ? "●" : "○"} ntfy</span>
        {status.last_error && <span className="push-error" title={status.last_error}>last push failed</span>}
      </div>
      {!anyChannel && (
        <span className="sub">
          Not set up. Run <code className="mono">uv run python -m jarvis.ops.notify telegram</code> in core/
        </span>
      )}
      <div className="row">
        {CHANNELS.map((c) => (
          <button
            key={c.id}
            className="btn"
            title={c.title}
            aria-pressed={n.channel === c.id}
            onClick={() => update({ notify: { channel: c.id } })}
          >
            {c.label}
          </button>
        ))}
        <button className="btn" onClick={testPush} disabled={!anyChannel || n.channel === "off"}>
          Send test push
        </button>
      </div>
      <div className="row">
        {CATEGORIES.map((c) => (
          <button
            key={c.id}
            className="btn"
            aria-pressed={n[c.id] !== false}
            onClick={() => update({ notify: { [c.id]: n[c.id] === false } })}
          >
            {c.label}
          </button>
        ))}
      </div>

      <h3>Daily</h3>
      <div className="row">
        <button className="btn" aria-pressed={briefOn} onClick={() => update({ behaviour: { brief_enabled: !briefOn } })}>
          Morning brief
        </button>
        <input
          className="time-field mono"
          type="time"
          aria-label="Morning brief time"
          value={b.morning_brief ?? "10:00"}
          disabled={!briefOn}
          onChange={(e) => e.target.value && update({ behaviour: { morning_brief: e.target.value } })}
        />
        <button
          className="btn"
          aria-pressed={b.brief_spoken !== false}
          disabled={!briefOn}
          onClick={() => update({ behaviour: { brief_spoken: b.brief_spoken === false } })}
        >
          Spoken
        </button>
        <button className="btn" onClick={() => runJob("brief")}>
          Run now
        </button>
      </div>
      <div className="row">
        <button className="btn" aria-pressed={summaryOn} onClick={() => update({ behaviour: { summary_enabled: !summaryOn } })}>
          Day summary
        </button>
        <input
          className="time-field mono"
          type="time"
          aria-label="Day summary time"
          value={b.nightly_summary ?? "21:00"}
          disabled={!summaryOn}
          onChange={(e) => e.target.value && update({ behaviour: { nightly_summary: e.target.value } })}
        />
        <button className="btn" onClick={() => runJob("summary")}>
          Write now
        </button>
      </div>
      <div className="row">
        <button className="btn" aria-pressed={prepOn} onClick={() => update({ behaviour: { meeting_prep: !prepOn } })}
          title="Ten minutes before a meeting: attendees and your last email with each">
          Meeting prep
        </button>
        <button
          className="btn"
          aria-pressed={b.meeting_prep_spoken !== false}
          disabled={!prepOn}
          onClick={() => update({ behaviour: { meeting_prep_spoken: b.meeting_prep_spoken === false } })}
        >
          Spoken
        </button>
      </div>
      <span className="sub">
        Run now and Write now also push to your phone. Pushes are one-line status notes, never email text.
      </span>
    </div>
  );
}
