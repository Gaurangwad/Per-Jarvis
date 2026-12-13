import type { DeepPartial, Settings, ThemeName, Usage } from "../lib/protocol";
import { WORLDS, WORLD_ORDER } from "../themes/seasons";

// "Auto" follows the season (themes/seasons.ts); the rest pin one world. Each swatch
// is a tiny slice of that world's sky over its dunes.
const THEMES: { id: ThemeName; label: string; swatch: string }[] = [
  { id: "auto", label: "Auto · follows the calendar", swatch: "conic-gradient(#c27238, #3a5079, #f3d8a6, #e5748a, #5a737b, #47283a, #c27238)" },
  ...WORLD_ORDER.map((id) => {
    const w = WORLDS[id];
    return { id, label: w.name, swatch: `linear-gradient(${w.sky[1]}, ${w.sky[2]} 55%, ${w.dunes[0]} 56%)` };
  }),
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
  testClaps: () => void;
}

/** Phase 1-2 subset of the settings panel. Phase 6 adds orb style, voices, etc. */
export function SettingsPanel({ settings, usage, providers, update, clearHistory, mic, playSample, testClaps, google, connectGoogle }: Props) {
  return (
    <div className="settings">
      <h3>Theme</h3>
      <div className="row">
        {THEMES.map((t) => (
          <button
            key={t.id}
            className="btn"
            aria-pressed={(settings.look.theme || "auto") === t.id}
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
          onClick={() => {
            // British → Gen Z → off → British
            const now = !settings.persona.wit ? "off" : settings.persona.tone === "genz" ? "genz" : "british";
            update(
              now === "british"
                ? { persona: { wit: true, tone: "genz" } }
                : now === "genz"
                  ? { persona: { wit: false } }
                  : { persona: { wit: true, tone: "british" } },
            );
          }}
          title="How Jarvis talks: dry British wit (with the odd bit of slang), full Gen Z, or plain"
        >
          Wit: {!settings.persona.wit ? "off" : settings.persona.tone === "genz" ? "Gen Z" : "British"}
        </button>
        <button
          className="btn"
          disabled={!settings.persona.wit}
          aria-pressed={settings.persona.wit && (settings.persona.sarcasm ?? "sometimes") !== "off"}
          onClick={() => {
            const order = ["off", "sometimes", "often"] as const;
            const now = settings.persona.sarcasm ?? "sometimes";
            update({ persona: { sarcasm: order[(order.indexOf(now) + 1) % order.length] } });
          }}
          title="Dry sarcasm on trivial questions only; never when something matters"
        >
          Sarcasm: {settings.persona.wit ? settings.persona.sarcasm ?? "sometimes" : "off"}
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
        <button
          className="btn"
          disabled={!mic || !settings.behaviour.clap_enabled}
          onClick={testClaps}
          title="Clap twice after pressing: Jarvis tunes the double clap to your claps and your mic"
        >
          Test claps
        </button>
        <button
          className="btn"
          aria-pressed={settings.behaviour.hide_on_blur !== false}
          onClick={() => update({ behaviour: { hide_on_blur: settings.behaviour.hide_on_blur === false } })}
          title="Hide Jarvis when you click into another app"
        >
          Hide on click-away: {settings.behaviour.hide_on_blur !== false ? "on" : "off"}
        </button>
        <button
          className="btn"
          aria-pressed={settings.behaviour.dock !== false}
          onClick={() => {
            // off → right → centre → left → off
            const order = ["off", "right", "centre", "left"] as const;
            const now = settings.behaviour.dock === false ? "off" : (settings.behaviour.dock_position ?? "right");
            const next = order[(order.indexOf(now) + 1) % order.length];
            update({ behaviour: next === "off" ? { dock: false } : { dock: true, dock_position: next } });
          }}
          title="A small strip above the taskbar while Jarvis rests"
        >
          Dock: {settings.behaviour.dock === false ? "off" : (settings.behaviour.dock_position ?? "right")}
        </button>
        <button
          className="btn"
          aria-pressed={settings.behaviour.hog_watch !== false}
          onClick={() => update({ behaviour: { hog_watch: settings.behaviour.hog_watch === false } })}
          title="Name the app when the laptop runs hot or memory fills, and offer to close it"
        >
          Hog watch: {settings.behaviour.hog_watch !== false ? "on" : "off"}
        </button>
        <button
          className="btn"
          aria-pressed={settings.behaviour.wormsign !== false}
          onClick={() => update({ behaviour: { wormsign: settings.behaviour.wormsign === false } })}
          title={`The dock rumbles after ${settings.behaviour.doomscroll_minutes ?? 60} min of reels, Shorts or YouTube in work hours`}
        >
          Wormsign: {settings.behaviour.wormsign !== false ? "on" : "off"}
        </button>
        <button
          className="btn"
          aria-pressed={(settings.behaviour.bedtime ?? "00:30") !== ""}
          onClick={() => update({ behaviour: { bedtime: (settings.behaviour.bedtime ?? "00:30") !== "" ? "" : "00:30" } })}
          title="After 12:30 AM the maw yawns and the desert dims"
        >
          Bedtime worm: {(settings.behaviour.bedtime ?? "00:30") !== "" ? "on" : "off"}
        </button>
        {settings.cricket && (
          <button
            className="btn"
            aria-pressed={settings.cricket.enabled}
            onClick={() => update({ cricket: { enabled: !settings.cricket!.enabled } })}
            title={`Live scores when ${settings.cricket.team} play; the worm surfaces for wickets and ${settings.cricket.star}`}
          >
            Cricket: {settings.cricket.enabled ? "on" : "off"}
          </button>
        )}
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
