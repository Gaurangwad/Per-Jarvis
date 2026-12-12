import type { DeepPartial, Settings, ThemeName, Usage } from "../lib/protocol";

const THEMES: { id: ThemeName; label: string; swatch: string }[] = [
  { id: "arc-reactor", label: "Arc Reactor", swatch: "oklch(0.82 0.13 210)" },
  { id: "mark-42", label: "Mark 42 Gold", swatch: "oklch(0.84 0.14 85)" },
  { id: "sandstorm", label: "Sandstorm", swatch: "oklch(0.8 0.12 70)" },
  { id: "stealth", label: "Stealth", swatch: "oklch(0.95 0 0)" },
  { id: "daylight", label: "Daylight", swatch: "oklch(0.58 0.15 250)" },
];

const ORBS = [
  { id: "maw", label: "Maw" },
  { id: "rings", label: "Rings" },
];

const ACCENTS: { id: string; label: string; voice: string }[] = [
  { id: "british", label: "British", voice: "bm_george" },
  { id: "american", label: "American", voice: "am_michael" },
  { id: "indian", label: "Indian", voice: "en-IN-PrabhatNeural" },
  { id: "chinese", label: "Chinese-accented", voice: "en-HK-SamNeural" },
];

interface Props {
  settings: Settings;
  usage: Usage;
  providers: string[];
  update: (patch: DeepPartial<Settings>) => void;
  mic: boolean;
  google: { client: boolean; signed_in: boolean };
  connectGoogle: () => void;
  playSample: () => void;
  clearHistory: () => void;
}

/** Phase 1-2 subset of the settings panel. Phase 6 adds orb style, voices, etc. */
export function SettingsPanel({ settings, usage, providers, update, clearHistory, mic, playSample, google, connectGoogle }: Props) {
  return (
    <div className="settings">
      <h3>Theme</h3>
      <div className="row">
        {THEMES.map((t) => (
          <button
            key={t.id}
            className="btn"
            aria-pressed={settings.look.theme === t.id}
            onClick={() => update({ look: { theme: t.id } })}
          >
            <span className="swatch" style={{ background: t.swatch }} />
            {t.label}
          </button>
        ))}
      </div>

      <h3>Orb</h3>
      <div className="row">
        {ORBS.map((o) => (
          <button
            key={o.id}
            className="btn"
            aria-pressed={(settings.look.orb === "rings" ? "rings" : "maw") === o.id}
            onClick={() => update({ look: { orb: o.id } })}
          >
            {o.label}
          </button>
        ))}
      </div>

      <h3>Voice</h3>
      <div className="row">
        {ACCENTS.map((a) => (
          <button
            key={a.id}
            className="btn"
            aria-pressed={settings.voice.accent === a.id}
            onClick={() => update({ voice: { accent: a.id, voice: a.voice } })}
          >
            {a.label}
          </button>
        ))}
        <button className="btn" onClick={playSample}>
          Play sample
        </button>
      </div>

      <h3>Behaviour</h3>
      <div className="row">
        <button
          className="btn"
          aria-pressed={settings.persona.wit}
          onClick={() => update({ persona: { wit: !settings.persona.wit } })}
        >
          British wit: {settings.persona.wit ? "on" : "off"}
        </button>
        <button
          className="btn"
          aria-pressed={settings.voice.mode === "vocal"}
          onClick={() => update({ voice: { mode: settings.voice.mode === "vocal" ? "text" : "vocal" } })}
        >
          Mode: {settings.voice.mode}
        </button>
        <button
          className="btn"
          aria-pressed={settings.look.density === "compact"}
          onClick={() =>
            update({ look: { density: settings.look.density === "compact" ? "comfortable" : "compact" } })
          }
        >
          Density: {settings.look.density}
        </button>
        <button
          className="btn"
          aria-pressed={settings.behaviour.clap_enabled}
          disabled={!mic}
          onClick={() => update({ behaviour: { clap_enabled: !settings.behaviour.clap_enabled } })}
        >
          Clap wake: {mic ? (settings.behaviour.clap_enabled ? "on" : "off") : "no mic"}
        </button>
        <button className="btn" onClick={clearHistory}>
          Clear conversation
        </button>
      </div>

      <h3>Google</h3>
      <div className="row">
        {google.client ? (
          <button className="btn" onClick={connectGoogle}>
            {google.signed_in ? "Signed in · sign in again" : "Connect Google"}
          </button>
        ) : (
          <span className="sub">
            Not set up. Run <code className="mono">uv run python -m jarvis.google.auth setup client_secret.json</code>
          </span>
        )}
        <button
          className="btn"
          aria-pressed={settings.mail?.summarizer === "gemini"}
          onClick={() => update({ mail: { summarizer: settings.mail?.summarizer === "gemini" ? "local" : "gemini" } })}
          title="Local keeps email text on this laptop"
        >
          Mail summaries: {settings.mail?.summarizer === "gemini" ? "Gemini" : "on this laptop"}
        </button>
      </div>

      <h3>Brains today</h3>
      <div className="usage mono">
        {settings.brain.providers.map((p) => (
          <span key={p} title={providers.includes(p) ? "configured" : "not configured"}>
            {providers.includes(p) ? "●" : "○"} {p} {usage[p] ?? 0}
          </span>
        ))}
        {usage.cache ? <span>cache {usage.cache}</span> : null}
      </div>
    </div>
  );
}
