import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import Markdown from "react-markdown";
import { Cards, SourceChips } from "./components/Cards";
import { ArrowUpIcon, GearIcon, MicIcon, StopIcon } from "./components/Icons";
import { Orb } from "./components/Orb";
import { ProceduralSky } from "./components/ui/ProceduralSky";
import { ThinkingOrb } from "./components/ui/VoiceOrb";
import { STAND_EASE, STAND_MS, WormBody } from "./components/WormBody";
import { rise } from "./components/wormRise";
import { CREST, ForeDune, Scene, type SceneApi } from "./components/Scene";
import { WORLDS, focusWorld, resolveWorld } from "./themes/seasons";
import { Scoreboard } from "./components/Scoreboard";
import { DOCK_H, DOCK_PAD, DOCK_W, drawDock, framePixels, type DockInfo } from "./components/dockFrame";
import { liveWorld } from "./themes/live";
import { SettingsPanel } from "./components/SettingsPanel";
import { DailySettings } from "./components/DailySettings";
import { MemoryList } from "./components/MemoryList";
import { Toasts, useToasts } from "./components/Toasts";
import type { Card, CoreEvent, CricketMatch, DeepPartial, Focus, WindowMode, Memory, NotifyStatus, OrbState, Settings, Sky, Source, Usage, Wormsign } from "./lib/protocol";
import { useCore } from "./lib/socket";
import { hideWindow, inTauri, onShellHide, showWindow } from "./lib/tauri";

interface Exchange {
  id: string;
  question: string;
  /** "jarvis": Jarvis started this one (morning brief, day summary); `question` is its label. */
  origin?: "jarvis";
  answer: string;
  sources: Source[];
  cards: Card[];
  notices: string[];
  activeTool?: string;
  provider?: string;
  error?: string;
}

type Visibility = "false" | "pre" | "true";
type Via = "clap" | "hotkey" | "api" | "dock";

const MAX_EXCHANGES = 12;
const TOOL_LABELS: Record<string, string> = {
  web_search: "Searching the web",
  read_page: "Reading a page",
  get_weather: "Checking the weather",
  upcoming_events: "Checking your calendar",
  find_meeting_slots: "Comparing calendars",
  choose_meeting_slot: "Preparing the invite",
  email_digest: "Reading your inbox",
  read_email_from: "Finding that email",
};

const SUGGESTIONS = ["Brief me", "What's next on my calendar?", "Summarise my email"];

/** The maw rests half-sunk in the foreground dune: its size, and how deep below the crest it sits. */
const MAW = 132;
const SINK = 40;

/** Bedtime runs from behaviour.bedtime (default 00:30) until 5 AM. "" turns it off. */
function inBedtime(at: string, d: Date): boolean {
  const m = /^(\d{1,2}):(\d{2})$/.exec(at.trim());
  if (!m) return false;
  const start = Number(m[1]) * 60 + Number(m[2]);
  const end = 5 * 60;
  const cur = d.getHours() * 60 + d.getMinutes();
  return start < end ? cur >= start && cur < end : cur >= start || cur < end;
}

function bedLine(d: Date, tone: "plain" | "british" | "genz"): string {
  const t = `${d.getHours() % 12 || 12}:${String(d.getMinutes()).padStart(2, "0")}`;
  if (tone === "plain") return `It's ${t}. Time to sleep.`;
  if (tone === "genz") return `It's ${t}, bestie. Log off. The spice isn't going anywhere.`;
  return `It's ${t}. The spice can wait. Go to sleep.`;
}

function greeting() {
  const h = new Date().getHours();
  return h < 5 ? "Working late" : h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

export default function App() {
  const [visible, setVisible] = useState<Visibility>("true");
  const [via, setVia] = useState<Via>("hotkey");
  const [exit, setExit] = useState<"instant" | "animated">("animated");
  const [orb, setOrb] = useState<OrbState>("idle");
  // Dev only: ?thinking shows a question waiting on an answer (the thinking orb).
  const devThinking = import.meta.env.DEV && new URLSearchParams(location.search).has("thinking");
  const [exchanges, setExchanges] = useState<Exchange[]>(() =>
    devThinking ? [{ id: "dev", question: "What's on my calendar tomorrow?", answer: "", sources: [], cards: [], notices: [] }] : [],
  );
  const [settings, setSettings] = useState<Settings | null>(null);
  const [usage, setUsage] = useState<Usage>({});
  const [providers, setProviders] = useState<string[]>([]);
  const [mic, setMic] = useState(false);
  const [google, setGoogle] = useState({ client: false, signed_in: false });
  const [memories, setMemories] = useState<Memory[]>([]);
  const [sky, setSky] = useState<Sky | null>(null);
  const [focus, setFocus] = useState<Focus>({ until: null });
  const [cricket, setCricket] = useState<CricketMatch | null>(null);
  const [windowMode, setWindowMode] = useState<WindowMode>("full");
  const [worm, setWorm] = useState<Wormsign>({ active: false });
  const [hogLine, setHogLine] = useState<string | null>(null);
  const hogTimer = useRef(0);
  const [surfacing, setSurfacing] = useState(0);
  const surfacedAt = useRef(0);
  const dockCanvas = useRef<HTMLCanvasElement | null>(null);
  const [moment, setMoment] = useState<string | null>(null);
  const [flare, setFlare] = useState(0);
  const momentTimer = useRef(0);
  const visibleRef = useRef<Visibility>("true");
  const sceneApi = useRef<SceneApi | null>(null);
  if (import.meta.env.DEV) (window as unknown as { __scene?: typeof sceneApi }).__scene = sceneApi;
  const [notify, setNotify] = useState<NotifyStatus>({ telegram: false, ntfy: false });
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

  // The worm surfacing on a clap summon (maw orb only). Kept cancellable so a
  // dismiss or another summon mid-rise never stacks animations.
  const wormRef = useRef<HTMLDivElement>(null);
  const sandRef = useRef<HTMLDivElement>(null);
  const stopRise = useRef<(() => void) | null>(null);
  const [emerge, setEmerge] = useState(0);
  const orbStyle = settings?.look.orb === "rings" ? "rings" : "maw";
  const orbStyleRef = useRef(orbStyle);
  orbStyleRef.current = orbStyle;

  const summon = useCallback(async (how: Via) => {
    // Growing out of the dock is the same rare moment as a clap: the worm surfaces.
    if (how === "dock") how = "clap";
    setVia(how);
    setWindowMode("full");
    stopRise.current?.();
    stopRise.current = null;
    if (how === "clap" && orbStyleRef.current === "maw" && wormRef.current && sandRef.current) {
      // Started before the window shows: WAAPI holds the worm below the sand from frame one.
      stopRise.current = rise(wormRef.current, sandRef.current, MAW, SINK);
      setEmerge((n) => n + 1);
    }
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

  // A cricket moment: the worm surfaces from the dune (while you can see it).
  const surface = useCallback(() => {
    if (visibleRef.current === "false" || orbStyleRef.current !== "maw" || !wormRef.current || !sandRef.current) return;
    stopRise.current?.();
    stopRise.current = rise(wormRef.current, sandRef.current, MAW, SINK);
    setEmerge((n) => n + 1);
  }, []);

  // Dev only: `__summon("clap")` in the browser console replays a clap summon without a mic.
  useEffect(() => {
    if (import.meta.env.DEV) (window as unknown as { __summon?: typeof summon }).__summon = summon;
  }, [summon]);

  /** Esc is a keyboard action, so it hides instantly; an orb click gets the 180 ms exit. */
  /** "blur": you clicked into another app. Hide at once (you're no longer looking)
   *  and leave the focus where you put it. */
  const dismiss = useCallback((how: "key" | "pointer" | "blur") => {
    setExit(how === "pointer" ? "animated" : "instant");
    stopRise.current?.();
    stopRise.current = null;
    setVisible("false");
    setShowSettings(false);
    if (how === "pointer") window.setTimeout(() => hideWindow(), 180);
    else hideWindow(how === "key");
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
          setNotify(e.notify ?? { telegram: false, ntfy: false });
          setMemories(e.memories ?? []);
          setSky(e.sky ?? null);
          setFocus(e.focus ?? { until: null });
          setCricket(e.cricket ?? null);
          setWindowMode(e.window ?? "full");
          setWorm(e.wormsign ?? { active: false });
          break;
        case "wormsign": {
          const { type: _t, surface: up, ...rest } = e;
          setWorm(rest);
          // Ignored too long: the worm surfaces (in the dock, or over the HUD).
          if (up) {
            surface();
            surfacedAt.current = performance.now();
            setSurfacing((n) => n + 1);
          }
          break;
        }
        case "hog":
          // The laptop is running hot: the dock names the culprit for a while.
          setHogLine(e.text);
          window.clearTimeout(hogTimer.current);
          hogTimer.current = window.setTimeout(() => setHogLine(null), 20000);
          surface();
          surfacedAt.current = performance.now();
          setSurfacing((n) => n + 1);
          break;
        case "window":
          setWindowMode(e.mode);
          break;
        case "cricket":
          setCricket(e.match);
          break;
        case "cricket.event":
          // The moment takes the board's bottom line for a while; the worm surfaces.
          setMoment(e.text);
          setFlare((n) => n + 1);
          window.clearTimeout(momentTimer.current);
          momentTimer.current = window.setTimeout(() => setMoment(null), 12000);
          surface();
          surfacedAt.current = performance.now();
          setSurfacing((n) => n + 1);
          break;
        case "focus":
          setFocus({ until: e.until, minutes: e.minutes });
          break;
        case "sky": {
          const { type: _t, ...rest } = e;
          setSky(rest);
          break;
        }
        case "memories":
          setMemories(e.items);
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
            [...xs, { id: e.id, question: e.text, origin: e.origin, answer: "", sources: [], cards: [], notices: [] }].slice(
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
          if (e.kind === "booked") {
            // Settle the invite this booking came from, so it no longer says "not booked yet".
            const proposal = (e.data as { proposal?: string }).proposal;
            setExchanges((xs) =>
              xs.map((x) => ({
                ...x,
                cards: x.cards.map((c) =>
                  c.kind === "invite" && (c.data as { proposal?: string }).proposal === proposal
                    ? ({ ...c, data: { ...(c.data as object), booked: true } } as Card)
                    : c,
                ),
              })),
            );
          }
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
    [patch, push, summon, dismiss, surface],
  );

  const { status, send } = useCore(onEvent);
  // Dev only: `__moment("Wicket! ...")` replays a cricket moment.
  useEffect(() => {
    if (import.meta.env.DEV)
      (window as unknown as { __moment?: (t: string) => void }).__moment = (text) =>
        onEvent({ type: "cricket.event", kind: "wicket", text, match: "dev" });
  }, [onEvent]);
  const sendRef = useRef(send);
  sendRef.current = send;
  useEffect(() => onShellHide((refocus) => sendRef.current({ type: "window.hide", refocus })), []);

  // Click away and Jarvis gets out of the way, like Spotlight. Only in the desktop
  // window (in dev the browser loses focus to devtools all the time), only while
  // shown, and not in the first moments after a summon while the core is still
  // juggling focus to bring the window up.
  const hideOnBlur = settings?.behaviour.hide_on_blur !== false;
  const shownAt = useRef(0);
  useEffect(() => {
    if (visible === "true") shownAt.current = performance.now();
  }, [visible]);
  useEffect(() => {
    if (import.meta.env.DEV || inTauri() || !hideOnBlur || visible === "false") return;
    const onBlur = () => {
      if (performance.now() - shownAt.current < 600) return;
      dismiss("blur");
    };
    window.addEventListener("blur", onBlur);
    return () => window.removeEventListener("blur", onBlur);
  }, [hideOnBlur, visible, dismiss]);
  const busy = orb === "thinking" || orb === "speaking" || orb === "listening";

  // The world follows the season when the theme is "auto", and the live desert
  // follows the sun: re-check every five minutes.
  // Dev only: ?date=2026-12-24 previews that day's world.
  const devDate = import.meta.env.DEV ? new URLSearchParams(location.search).get("date") : null;
  const [now, setNow] = useState(() => (devDate ? new Date(devDate.includes("T") ? devDate : `${devDate}T12:00`) : new Date()));
  useEffect(() => {
    if (devDate) return;
    const t = window.setInterval(() => setNow(new Date()), 5 * 60 * 1000);
    return () => window.clearInterval(t);
  }, [devDate]);
  // Dev only: ?sky=rain|storm|overcast|fog previews real weather.
  const devSky = import.meta.env.DEV ? new URLSearchParams(location.search).get("sky") : null;
  // Dev only: ?world=birthday pins a world.
  const devWorld = import.meta.env.DEV ? new URLSearchParams(location.search).get("world") : null;
  // Dev only: ?busy pins the thinking state for the scene (wormsign).
  const devBusy = import.meta.env.DEV && new URLSearchParams(location.search).has("busy");
  // Dev only: ?worm previews an active wormsign, ?bedtime pins bedtime, ?stand pins the standing worm.
  const devWorm = import.meta.env.DEV && new URLSearchParams(location.search).has("worm");
  const devBed = import.meta.env.DEV && new URLSearchParams(location.search).has("bedtime");
  const devStand = import.meta.env.DEV && new URLSearchParams(location.search).has("stand");
  const wormNow: Wormsign = devWorm
    ? { active: true, stage: 1, minutes: 64, what: "reels", text: "Wormsign. 64 min of reels. Touch sand?" }
    : worm;
  const wormHint = wormNow.active || Boolean(wormNow.pending);
  // Bedtime: a minute clock, so "It's 1:40" stays true.
  const [clock, setClock] = useState(() => new Date());
  useEffect(() => {
    const t = window.setInterval(() => {
      const n = new Date();
      setClock((d) => (d.getMinutes() === n.getMinutes() ? d : n));
    }, 15000);
    return () => window.clearInterval(t);
  }, []);
  const tone = !settings?.persona.wit ? "plain" : settings.persona.tone === "genz" ? "genz" : "british";
  const bedtime = devBed || inBedtime(settings?.behaviour.bedtime ?? "00:30", clock);
  const sleepLine = bedtime ? bedLine(clock, tone) : null;
  const liveSky = devSky ? ({ conditions: devSky } as Sky) : sky;
  const lat = settings?.location.lat ?? 12.97;
  const lon = settings?.location.lon ?? 77.59;
  // Dev only: ?cricket previews a live match.
  const devCricket = import.meta.env.DEV && new URLSearchParams(location.search).has("cricket");
  const match: CricketMatch | null = devCricket
    ? {
        id: "dev", title: "1st ODI", state: "in", status: "India chose to bat",
        teams: [
          { name: "India", abbr: "IND", score: "187/3 (32.4 ov)", batting: true },
          { name: "Sri Lanka", abbr: "SL", score: "" },
        ],
        batters: [{ name: "V Kohli", runs: 52, balls: 48 }, { name: "KL Rahul", runs: 31, balls: 40 }],
      }
    : cricket;
  const team = settings?.cricket?.team ?? "India";
  // A live match of yours lights the floodlights, unless you pinned a theme yourself.
  const theme0 = devWorld ?? (devDate ? "auto" : settings?.look.theme);
  const matchLive = match?.state === "in" && (theme0 ?? "auto") === "auto";
  const matchName = match ? match.teams.map((t) => t.name).join(" v ") : "";
  const baseWorld = useMemo(
    () =>
      matchLive
        ? { ...WORLDS["match-day"], name: matchName, tagline: `${match?.title ?? "Match day"}. Floodlights on.` }
        : liveWorld(resolveWorld(theme0, now, settings?.persona.birthday), now, { lat, lon }, liveSky),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [theme0, settings?.persona.birthday, now, lat, lon, liveSky?.conditions, liveSky?.cloud, devDate, matchLive, matchName],
  );

  // Focus mode: a slow sandstorm with the time left, until it clears.
  // Dev only: ?focus=38 previews 38 minutes of focus.
  const devFocus = import.meta.env.DEV ? new URLSearchParams(location.search).get("focus") : null;
  const [devFocusAt] = useState(() => (devFocus ? new Date(Date.now() + Number(devFocus) * 60000).toISOString() : null));
  const focusIso = devFocusAt ?? focus.until;
  const [tick, setTick] = useState(() => Date.now());
  useEffect(() => {
    if (!focusIso) return;
    setTick(Date.now());
    const t = window.setInterval(() => setTick(Date.now()), 20000);
    return () => window.clearInterval(t);
  }, [focusIso]);
  const focusUntil = focusIso ? new Date(focusIso) : null;
  const focusing = Boolean(focusUntil && focusUntil.getTime() > tick);
  const world = useMemo(
    () => (focusing && focusUntil ? focusWorld(focusUntil, new Date(tick)) : baseWorld),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [focusing, focusIso, tick, baseWorld],
  );

  // Theme tokens live on <html>; a short blur hides the crossfade overlap.
  const theme = world.palette ?? world.id;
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
  }, [exchanges, showSettings]);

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

  const ask = (text: string) => {
    if (status !== "open") {
      push("Core is offline. Start it with: uv run python -m jarvis", "error");
      return;
    }
    send({ type: "ask", text });
  };

  const submit = (ev: React.FormEvent) => {
    ev.preventDefault();
    const text = draft.trim();
    if (!text) return;
    ask(text);
    if (status === "open") setDraft("");
  };

  const update = (p: DeepPartial<Settings>) => send({ type: "settings.update", patch: p });
  const placeholder =
    orb === "listening" ? "Listening…" : orb === "speaking" ? "Speaking… (Esc to stop)" : orb === "thinking" ? "Thinking… (Esc to stop)"
      : wormHint ? "Type \u201cclose please\u201d to send the worm back" : "Ask Jarvis";
  const isVisible = visible !== "false";
  visibleRef.current = visible;

  // Dismissed, Jarvis rests in the dock (a native strip the core shows above the
  // taskbar). The page draws its picture and sends it over. Dev only: ?dock
  // shows that picture in the page instead.
  const devDock = import.meta.env.DEV && new URLSearchParams(location.search).has("dock");
  const docked = windowMode === "dock";
  // Only the desktop window (opened by the core with ?shell) sends the dock its
  // picture; a browser tab on the same core must not overwrite it.
  const realShell = !import.meta.env.DEV && new URLSearchParams(location.search).has("shell");

  // The dock's one line: a cricket moment, the score, the focus timer, or what Jarvis is doing.
  const batting = match?.teams.find((t) => t.batting);
  const dockInfo: DockInfo = moment
    ? { line: moment, tone: "moment" }
    : hogLine
      ? { line: hogLine, sub: "Open Jarvis to close it, or leave it", tone: "moment" }
    : wormNow.active
      ? { line: wormNow.text ?? "Wormsign.", sub: "Open Jarvis and type \u201cclose please\u201d", tone: "worm" }
    : match && match.state === "in"
      ? {
          line: match.teams.map((t) => `${t.abbr}${t.score ? " " + t.score.replace(" ov)", ")") : ""}`).join(" v "),
          sub: match.batters?.length
            ? match.batters.map((b) => `${b.name.split(" ").pop()} ${b.runs}*`).join(" · ")
            : match.status || batting?.name,
          tone: "live",
        }
      : focusing && focusUntil
        ? { line: world.name, sub: "Alerts muted", tone: "focus" }
        : orb === "thinking"
          ? { line: "Thinking…" }
          : orb === "speaking"
            ? { line: "Speaking…" }
            : orb === "listening"
              ? { line: "Listening…" }
              : sleepLine
                ? { line: sleepLine, sub: "Bedtime", tone: "night" }
                : { line: "Jarvis", sub: `${settings?.behaviour.hotkey ?? "Ctrl+Alt+J"} or clap twice` };

  // Draw the dock whenever what it shows changes; animate only while the worm
  // surfaces (2.6 s) or Jarvis listens or thinks. Timers, not animation frames:
  // the page is hidden while docked, and hidden pages get no frames.
  useEffect(() => {
    if (!(docked && realShell) && !devDock) return;
    const canvas = dockCanvas.current ?? (dockCanvas.current = document.createElement("canvas"));
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const breathing = !reduced && (orb === "listening" || orb === "thinking");
    // Wormsign: the sand rumbles in bursts (1.6 s of every 4 s), so the dock
    // isn't streaming frames for as long as the scrolling goes on.
    const rumbling = !reduced && wormNow.active;
    const began = performance.now();
    let timer = 0;
    const frame = () => {
      const now = performance.now();
      const p = surfacedAt.current ? (now - surfacedAt.current) / 2600 : 1;
      const surface = !reduced && p < 1 ? p : null;
      const breathe = breathing ? ((now - began) / 1400) % 1 : null;
      const cycle = (now - began) % 4000;
      const rumble = rumbling && cycle < 1600 ? cycle / 1600 : null;
      drawDock(canvas, world, dockInfo, { surface, breathe, rumble, night: bedtime }, window.devicePixelRatio || 1);
      if (docked && realShell) sendRef.current({ type: "dock.frame", ...framePixels(canvas) });
      if (surface !== null || breathe !== null || rumble !== null) timer = window.setTimeout(frame, surface !== null ? 42 : rumble !== null ? 80 : 90);
      else if (rumbling) timer = window.setTimeout(frame, 4000 - cycle);
    };
    frame();
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [docked, devDock, world, dockInfo.line, dockInfo.sub, dockInfo.tone, orb, surfacing, theme, wormNow.active, bedtime]);

  // While Jarvis speaks, the worm rises out of the sand and stands, swaying,
  // sand pouring off its lip; the composer steps aside for it. Typing brings
  // the composer straight back. Maw only, and never with reduced motion.
  const composerRef = useRef<HTMLFormElement>(null);
  const [standBy, setStandBy] = useState(70);
  useLayoutEffect(() => {
    // Rise exactly into the composer's place (its height, the panel gap, the bottom inset).
    const h = composerRef.current?.offsetHeight;
    if (h) setStandBy(h + 20);
  }, [density]);
  const reducedMotion = useMemo(() => window.matchMedia("(prefers-reduced-motion: reduce)").matches, []);
  const standing =
    !reducedMotion && orbStyle === "maw" && visible === "true" && !showSettings && !draft && (orb === "speaking" || devStand);

  // A click on open sky or sand (not on words or controls) wakes the world up:
  // walkers cross the dune, or a flier lifts off. Selecting text never counts.
  const pokeWorld = (e: React.MouseEvent) => {
    const el = e.target as HTMLElement;
    if (el.closest("button, a, input, textarea, kbd, .card, .bubble, .answer, .composer, .sheet, .toast, .from-jarvis, .empty-title, .empty-sub, .notice, .meta, .status-line, .error")) return;
    if (window.getSelection()?.toString()) return;
    sceneApi.current?.poke(e.clientX, e.clientY);
  };
  const latest = exchanges[exchanges.length - 1];

  return (
    <>
    {devDock && (
      <canvas
        className="dock-preview"
        ref={dockCanvas}
        style={{ width: DOCK_W + DOCK_PAD * 2, height: DOCK_H + DOCK_PAD * 2 }}
      />
    )}
    <div className={`stage${theming ? " theming" : ""}`} onClick={pokeWorld}>
      <ProceduralSky world={world} paused={windowMode !== "full"} />
      <Scene world={world} busy={orb === "thinking" || devBusy || wormNow.active} api={sceneApi} paused={windowMode !== "full"} clearSky />
      {/* Bedtime: the desert dims (the words and the maw stay readable). */}
      <div className="night-dim" data-on={bedtime || undefined} aria-hidden />
      <div
        className="hud"
        data-visible={visible}
        data-via={via}
        data-exit={exit}
        data-orb={orbStyle}
        data-stand={standing || undefined}
        data-night={bedtime || undefined}
        style={{ "--crest": `${CREST}px`, "--sink": `${SINK}px`, "--maw": `${orbStyle === "maw" ? MAW : 72}px`, "--stand": `${standBy}px` } as React.CSSProperties}
      >
        <div className="slot orb-slot">
          {/* The burrow clips the worm at the sand line; the sand layer is not clipped. */}
          <div className="burrow">
            <div className="worm" ref={wormRef}>
              <div className="stand" style={standing ? { transition: `transform ${STAND_MS}ms ${STAND_EASE}` } : undefined}>
                <div className="sway">
                  {orbStyle === "maw" && <WormBody width={Math.round(MAW * 0.72)} />}
                  <Orb
                    state={orb}
                    variant={orbStyle}
                    size={orbStyle === "maw" ? MAW : undefined}
                    frost={world.frost}
                    emerge={emerge}
                    levelRef={levelRef}
                    yawn={bedtime}
                    visible
                    dim={!isVisible}
                    onClick={() => {
                      // The maw is the ear: click it to talk, or to stop it talking. Esc hides Jarvis.
                      if (!isVisible) summon("hotkey");
                      else if (orb === "speaking") send({ type: "cancel" });
                      else if (mic && !busy) send({ type: "listen" });
                      else inputRef.current?.focus();
                    }}
                  />
                </div>
              </div>
            </div>
          </div>
        </div>
        <ForeDune world={world} />
        <div className="sand" ref={sandRef} data-frost={world.frost || undefined} style={{ bottom: CREST }} aria-hidden />

        <div className="slot panel-wrap">
          <section className="panel" aria-hidden={!isVisible} data-score={match && !showSettings ? true : undefined}>
            <header className="panel-head">
              <span className="status-dot" data-status={status} title={`core ${status}`} />
              <span className="wordmark">Jarvis</span>
              <span className="season" key={world.id}>{world.name}</span>
              {settings?.voice.mode === "vocal" && <span className="badge">Voice</span>}
              <span className="spacer" />
              <kbd>{settings?.behaviour.hotkey ?? "Ctrl+Alt+J"}</kbd>
              <button
                className="btn icon"
                onClick={() => setShowSettings((s) => !s)}
                aria-pressed={showSettings}
                aria-label="Settings"
                title="Settings"
              >
                <GearIcon />
              </button>
            </header>

            {match && !showSettings && <Scoreboard match={match} team={team} moment={moment} flare={flare} />}

            {showSettings && settings ? (
              <div className="view sheet" key="settings">
              <SettingsPanel
                settings={settings}
                usage={usage}
                providers={providers}
                update={update}
                mic={mic}
                google={google}
                connectGoogle={() => send({ type: "google.auth" })}
                playSample={() => send({ type: "voice.sample" })}
                testClaps={() => send({ type: "clap.test" })}
                clearHistory={() => {
                  send({ type: "history.clear" });
                  setExchanges([]);
                }}
              />
              <DailySettings
                settings={settings}
                status={notify}
                update={update}
                runJob={(job) => send({ type: "ops.run", job })}
                testPush={() => send({ type: "notify.test" })}
              />
              <MemoryList items={memories} forget={(id) => send({ type: "memory.forget", id })} />
              </div>
            ) : (
              <div className="scroll view" key="chat" ref={scrollRef}>
                {exchanges.length === 0 && (
                  <div className="empty">
                    <div className="empty-title">{status === "open" ? `${greeting()}.` : "Waking up…"}</div>
                    <div className="empty-sub">
                      {status !== "open"
                        ? "Waiting for the core on 127.0.0.1:8765."
                        : wormNow.active && wormNow.text
                          ? wormNow.text
                          : sleepLine ?? world.tagline}
                    </div>
                    {status === "open" && (
                      <div className="chips">
                        {(focusing ? ["How long left?", "End focus"] : SUGGESTIONS).map((s) => (
                          <button key={s} className="chip suggestion" onClick={() => ask(s)}>
                            {s}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                )}
                {exchanges.map((x) => (
                  <article key={x.id} className="exchange">
                    {x.origin === "jarvis" ? (
                      <div className="from-jarvis" aria-label={`From Jarvis: ${x.question}`}>
                        From Jarvis
                      </div>
                    ) : (
                      <div className="bubble">{x.question}</div>
                    )}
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
                    {(x.activeTool || (x === latest && (orb === "thinking" || devThinking) && !x.answer && !x.error && !x.provider)) && (
                      <div className="status-line" key={x.activeTool ?? "thinking"}>
                        <ThinkingOrb size={40} />
                        <span className="shimmer">
                          {x.activeTool ? (TOOL_LABELS[x.activeTool] ?? x.activeTool) : "Thinking"}…
                        </span>
                      </div>
                    )}
                    {x.error && <div className="error">{x.error}</div>}
                    <SourceChips sources={x.sources} />
                    {x.provider && x === latest && !x.origin && (
                      <div className="meta mono">
                        via {x.provider}
                      </div>
                    )}
                  </article>
                ))}
              </div>
            )}

            <form className="composer" ref={composerRef} onSubmit={submit}>
              <input
                className="field"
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
                  <MicIcon />
                </button>
              )}
              {busy ? (
                <button type="button" className="send stop" onClick={() => send({ type: "cancel" })} aria-label="Stop" title="Stop (Esc)">
                  <StopIcon />
                </button>
              ) : (
                <button type="submit" className="send" disabled={!draft.trim()} aria-label="Ask" title="Ask (Enter)">
                  <ArrowUpIcon />
                </button>
              )}
            </form>
          </section>
        </div>
      </div>
      <Toasts toasts={toasts} dismiss={dismissToast} />
    </div>
    </>
  );
}
