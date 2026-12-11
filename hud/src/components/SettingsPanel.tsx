import type { DeepPartial, Settings, ThemeName, Usage } from "../lib/protocol";

const THEMES: { id: ThemeName; label: string; swatch: string }[] = [
  { id: "arc-reactor", label: "Arc Reactor", swatch: "oklch(0.82 0.13 210)" },
  { id: "mark-42", label: "Mark 42 Gold", swatch: "oklch(0.84 0.14 85)" },
  { id: "stealth", label: "Stealth", swatch: "oklch(0.95 0 0)" },
  { id: "daylight", label: "Daylight", swatch: "oklch(0.58 0.15 250)" },
];

interface Props {
  settings: Settings;
  usage: Usage;
  providers: string[];
  update: (patch: DeepPartial<Settings>) => void;
  clearHistory: () => void;
}

/** Phase 1-2 subset of the settings panel. Phase 6 adds orb style, voices, etc. */
export function SettingsPanel({ settings, usage, providers, update, clearHistory }: Props) {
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
        <button className="btn" onClick={clearHistory}>
          Clear conversation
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
