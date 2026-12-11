import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import { Cards, SourceChips } from "./components/Cards";
import { Orb } from "./components/Orb";
import { SettingsPanel } from "./components/SettingsPanel";
import { Toasts, useToasts } from "./components/Toasts";
import type { Card, CoreEvent, DeepPartial, OrbState, Settings, Source, Usage } from "./lib/protocol";
import { useCore } from "./lib/socket";
import { hideWindow, showWindow } from "./lib/tauri";

interface Exchange {
  id: string;
  question: string;
  answer: string;
  sources: Source[];
  cards: Card[];
  notices: string[];
  activeTool?: string;
  provider?: string;
  error?: string;
}

type Visibility = "false" | "pre" | "true";
type Via = "clap" | "hotkey" | "api";

const MAX_EXCHANGES = 12;
const TOOL_LABELS: Record<string, string> = {
  web_search: "Searching the web",
  read_page: "Reading a page",
  get_weather: "Checking the weather",
};

export default function App() {
  const [visible, setVisible] = useState<Visibility>("true");
  const [via, setVia] = useState<Via>("hotkey");
  const [exit, setExit] = useState<"instant" | "animated">("animated");
  const [orb, setOrb] = useState<OrbState>("idle");
  const [exchanges, setExchanges] = useState<Exchange[]>([]);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [usage, setUsage] = useState<Usage>({});
  const [providers, setProviders] = useState<string[]>([]);
  const [mic, setMic] = useState(false);
  const [google, setGoogle] = useState({ client: false, signed_in: false });
  const levelRef = useRef<number | undefined>(undefined);
  const [showSettings, setShowSettings] = useState(false);
  const [draft, setDraft] = useState("");
  const [theming, setTheming] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const { toasts, push, dismiss: dismissToast } = useToasts();

  const patch = useCallback((id: string, fn: (x: Exchange) => Exchange) => {
    setExchanges((xs) => xs.map((x) => (x.id === id ? fn(x) : x)));
  }, []);

  const summon = useCallback(async (how: Via) => {
    setVia(how);
    await showWindow();
    if (how === "clap") {
      // Set the "before" frame (scale 0.9, blur 8px) with no transition, then animate in.
      setVisible("pre");
      requestAnimationFrame(() => requestAnimationFrame(() => setVisible("true")));
    } else {
      setVisible("true");
    }
    inputRef.current?.focus();
  }, []);

  /** Esc is a keyboard action, so it hides instantly; an orb click gets the 180 ms exit. */
  const dismiss = useCallback((how: "key" | "pointer") => {
    setExit(how === "key" ? "instant" : "animated");
    setVisible("false");
    setShowSettings(false);
    if (how === "key") hideWindow();
    else window.setTimeout(hideWindow, 180);
  }, []);

  const onEvent = useCallback(
    (e: CoreEvent) => {
      switch (e.type) {
        case "hello":
          setSettings(e.settings);
          setUsage(e.usage);
          setProviders(e.providers);
          setMic(Boolean(e.voice?.mic));
          setGoogle(e.google ?? { client: false, signed_in: false });
          break;
        case "level":
          levelRef.current = e.value;
          break;
        case "dismiss":
          dismiss("pointer");
          break;
        case "summon":
          summon(e.via);
          break;
        case "state":
          setOrb(e.value);
          if (e.value !== "listening" && e.value !== "speaking") levelRef.current = undefined;
          break;
        case "ask":
          setExchanges((xs) =>
            [...xs, { id: e.id, question: e.text, answer: "", sources: [], cards: [], notices: [] }].slice(
              -MAX_EXCHANGES,
            ),
          );
          break;
        case "token":
          patch(e.id, (x) => ({ ...x, answer: x.answer + e.text, activeTool: undefined }));
          break;
        case "reset":
          patch(e.id, (x) => ({ ...x, answer: "", sources: [], cards: [] }));
          break;
        case "notice":
          patch(e.id, (x) => ({ ...x, notices: [...x.notices, e.text] }));
          break;
        case "tool":
          patch(e.id, (x) => ({ ...x, activeTool: e.name }));
          break;
        case "sources":
          patch(e.id, (x) => ({
            ...x,
            sources: [...x.sources, ...e.items.filter((s) => !x.sources.some((o) => o.url === s.url))],
          }));
          break;
        case "card": {
          const card = { kind: e.kind, data: e.data } as Card;
          patch(e.id, (x) => ({ ...x, cards: [...x.cards, card] }));
          break;
        }
        case "done":
          patch(e.id, (x) => ({ ...x, provider: e.provider, activeTool: undefined }));
          break;
        case "error":
          patch(e.id, (x) => ({ ...x, error: e.message, activeTool: undefined }));
          break;
        case "settings":
          setSettings(e.settings);
          break;
        case "usage":
          setUsage(e.usage);
          break;
        case "toast":
          push(e.message, e.level);
          break;
      }
    },
    [patch, push, summon, dismiss],
  );

  const { status, send } = useCore(onEvent);
  const busy = orb === "thinking" || orb === "speaking" || orb === "listening";

  // Theme tokens live on <html>; a short blur hides the crossfade overlap.
  const theme = settings?.look.theme ?? "arc-reactor";
  const density = settings?.look.density ?? "comfortable";
  const firstTheme = useRef(true);
  useLayoutEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.documentElement.dataset.density = density;
    if (firstTheme.current) {
      firstTheme.current = false;
      return;
    }
    setTheming(true);
    const t = window.setTimeout(() => setTheming(false), 200);
    return () => window.clearTimeout(t);
  }, [theme, density]);

  useEffect(() => {
    if (settings) document.documentElement.style.setProperty("--radius", `${settings.look.radius}px`);
  }, [settings]);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [exchanges]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (busy) send({ type: "cancel" });
        else dismiss("key");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [dismiss, busy, send]);

  const submit = (ev: React.FormEvent) => {
    ev.preventDefault();
    const text = draft.trim();
    if (!text) return;
    if (status !== "open") {
      push("Core is offline. Start it with: uv run python -m jarvis", "error");
      return;
    }
    send({ type: "ask", text });
    setDraft("");
  };

  const update = (p: DeepPartial<Settings>) => send({ type: "settings.update", patch: p });
  const placeholder =
    orb === "listening" ? "Listening…" : orb === "speaking" ? "Speaking… (Esc to stop)" : orb === "thinking" ? "Thinking… (Esc to stop)" : "Ask Jarvis";
  const isVisible = visible !== "false";
  const latest = exchanges[exchanges.length - 1];

  return (
    <div className={`stage${theming ? " theming" : ""}`}>
      <div className="hud" data-visible={visible} data-via={via} data-exit={exit}>
        <div className="slot orb-slot">
          <Orb
            state={orb}
            levelRef={levelRef}
            visible
            dim={!isVisible}
            onClick={() => (isVisible ? dismiss("pointer") : summon("hotkey"))}
          />
        </div>

        <div className="slot panel-wrap">
          <section className="panel" aria-hidden={!isVisible}>
            <header className="panel-head">
              <span className="status-dot" data-status={status} title={`core ${status}`} />
              <span>Jarvis</span>
              {settings?.voice.mode === "vocal" && <span>· voice</span>}
              <span className="spacer" />
              <kbd>{settings?.behaviour.hotkey ?? "Ctrl+Alt+J"}</kbd>
              <button className="btn icon" onClick={() => setShowSettings((s) => !s)} aria-pressed={showSettings}>
                Settings
              </button>
            </header>

            {showSettings && settings ? (
              <SettingsPanel
                settings={settings}
                usage={usage}
                providers={providers}
                update={update}
                mic={mic}
                google={google}
                connectGoogle={() => send({ type: "google.auth" })}
                playSample={() => send({ type: "voice.sample" })}
                clearHistory={() => {
                  send({ type: "history.clear" });
                  setExchanges([]);
                }}
              />
            ) : (
              <div className="scroll" ref={scrollRef}>
                {exchanges.length === 0 && (
                  <div className="question">
                    {status === "open"
                      ? "Ask me anything. Try “what's the weather?” or “latest news on Chandrayaan”."
                      : "Waiting for the core on 127.0.0.1:8765…"}
                  </div>
                )}
                {exchanges.map((x) => (
                  <article key={x.id} style={{ display: "contents" }}>
                    <div className="question">{x.question}</div>
                    {x.notices.map((n, i) => (
                      <div key={i} className="notice">
                        {n}
                      </div>
                    ))}
                    <Cards cards={x.cards} act={send} />
                    {x.answer && (
                      <div className="answer">
                        <Markdown>{x.answer}</Markdown>
                      </div>
                    )}
                    {x.activeTool && <div className="notice">{TOOL_LABELS[x.activeTool] ?? x.activeTool}…</div>}
                    {x.error && <div className="error">{x.error}</div>}
                    <SourceChips sources={x.sources} />
                    {x.provider && x === latest && (
                      <div className="meta mono">
                        via {x.provider}
                      </div>
                    )}
                  </article>
                ))}
              </div>
            )}

            <form className="composer" onSubmit={submit}>
              <input
                ref={inputRef}
                autoFocus
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                placeholder={placeholder}
                aria-label="Ask Jarvis"
              />
              {mic && !busy && (
                <button
                  type="button"
                  className="btn icon"
                  onClick={() => send({ type: "listen" })}
                  aria-label="Speak a question"
                  title="Speak a question"
                >
                  Mic
                </button>
              )}
              {busy ? (
                <button type="button" className="btn" onClick={() => send({ type: "cancel" })}>
                  Stop
                </button>
              ) : (
                <button type="submit" className="btn primary">
                  Ask
                </button>
              )}
            </form>
          </section>
        </div>
      </div>
      <Toasts toasts={toasts} dismiss={dismissToast} />
    </div>
  );
}
