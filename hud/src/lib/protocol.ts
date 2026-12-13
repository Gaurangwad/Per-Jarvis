// Mirrors the event list at the top of core/jarvis/server.py.

export type OrbState = "idle" | "listening" | "thinking" | "speaking";
export type ThemeName =
  | "auto" // follows the season (hud/src/themes/seasons.ts)
  | "desert" // the desert by time of day and real weather (hud/src/themes/live.ts)
  | "sandstorm" | "winter-dunes" | "new-year" | "kite-skies" | "holi" | "monsoon" | "diwali"
  | "match-day" | "birthday" | "launch"
  | "arc-reactor" | "mark-42" | "stealth" | "daylight";

export interface Source {
  title: string;
  url: string;
}

export interface WeatherData {
  location: string;
  temperature: number;
  feels_like: number;
  conditions: string;
  high: number;
  low: number;
  rain_chance: number;
  rain_time: string | null;
  umbrella: boolean;
}

export type Card = { kind: "weather"; data: WeatherData } | { kind: string; data: unknown };

export interface Settings {
  /** birthday: "MM-DD", for the birthday world. */
  /** tone: "british" (dry wit, a dash of Gen Z slang) or "genz". */
  persona: { wit: boolean; tone?: "british" | "genz"; sarcasm?: "off" | "sometimes" | "often"; birthday?: string };
  voice: { mode: "text" | "vocal"; accent: string; voice: string; speed: number };
  brain: { providers: string[]; [k: string]: unknown };
  location: { label: string; lat: number; lon: number; timezone: string };
  look: { theme: ThemeName; orb: string; density: string; radius: number };
  mail?: { summarizer: "local" | "gemini"; hours?: number };
  notify: NotifySettings;
  behaviour: {
    hotkey: string;
    followup_seconds: number;
    clap_enabled: boolean;
    clap_sensitivity: number;
    hide_on_blur?: boolean;
    dock?: boolean;
    dock_position?: "left" | "centre" | "right";
    focus_minutes?: number;
    focus_allow_prep?: boolean;
    hog_watch?: boolean;
    hog_spoken?: boolean;
    wormsign?: boolean;
    doomscroll_minutes?: number;
    /** "HH:MM" after midnight: the maw yawns and the desert dims until 5 AM ("" = off). */
    bedtime?: string;
    [k: string]: unknown;
  };
  cricket?: { enabled: boolean; team: string; star: string; spoken: boolean };
}

export type NotifyChannel = "auto" | "telegram" | "ntfy" | "both" | "off";
export interface NotifySettings {
  channel: NotifyChannel;
  brief: boolean;
  summary: boolean;
  booked: boolean;
  digest: boolean;
  account: boolean;
  [k: string]: unknown;
}
/** Which push channels have their secrets saved (the secrets never reach the HUD). */
export interface NotifyStatus {
  telegram: boolean;
  ntfy: boolean;
  last_error?: string | null;
}

export type Usage = Record<string, number>;

/** Real conditions at the user's location (core/jarvis/ops/sky.py). */
export type WindowMode = "full" | "dock" | "hidden";

/** Doomscrolling in work hours (core/jarvis/ops/wormsign.py). */
export interface Wormsign {
  active: boolean;
  /** Rumbled this session and not sent back yet: keep the "close please" hint. */
  pending?: boolean;
  stage?: number;
  minutes?: number;
  what?: string;
  text?: string;
}

export interface HogData {
  text: string;
  app: string;
  reason: "cpu" | "mem";
  offer: string | null;
  cpu: number;
  mem: string;
  mem_pct: number;
  tabs: number | null;
  cpu_total?: number;
}

export type CricketEventKind = "wicket" | "star_in" | "star_50" | "star_100" | "result";
export interface CricketTeam {
  name: string;
  abbr: string;
  score: string;
  batting?: boolean;
}
/** A live (or today's) match for the followed team, from ESPN's public scoreboard. */
export interface CricketMatch {
  id: string;
  title: string; // "1st ODI"
  state: "pre" | "in" | "post";
  status: string; // "India need 45 from 30 balls", "India won by 5 wickets"
  teams: CricketTeam[];
  /** Batters at the crease. */
  batters?: { name: string; runs: number; balls: number }[];
  start?: string;
}

/** Focus mode: until is an ISO time, or null when focus is off. */
export interface Focus {
  until: string | null;
  minutes?: number | null;
}

export interface Sky {
  conditions: "clear" | "cloudy" | "overcast" | "fog" | "rain" | "storm" | "snow";
  cloud?: number | null;
  sunrise?: string;
  sunset?: string;
}

/** Something you asked Jarvis to remember (stored only on the laptop). */
export interface Memory {
  id: number;
  ts: string;
  text: string;
}

export type CoreEvent =
  | {
      type: "hello";
      version: string;
      settings: Settings;
      usage: Usage;
      providers: string[];
      voice?: { enabled: boolean; mic: boolean };
      google?: { client: boolean; signed_in: boolean };
      notify?: NotifyStatus;
      memories?: Memory[];
      sky?: Sky | null;
      focus?: Focus;
      cricket?: CricketMatch | null;
      wormsign?: Wormsign;
      window?: WindowMode;
    }
  | ({ type: "sky" } & Sky)
  | ({ type: "focus" } & Focus)
  | { type: "cricket"; match: CricketMatch | null }
  | { type: "cricket.event"; kind: CricketEventKind; text: string; match: string }
  | { type: "window"; mode: WindowMode }
  | { type: "hog"; text: string }
  | ({ type: "wormsign"; surface?: boolean } & Wormsign)
  | { type: "memories"; items: Memory[] }
  | { type: "summon"; via: "hotkey" | "clap" | "api" | "dock" }
  | { type: "state"; value: OrbState }
  | { type: "ask"; id: string; text: string; origin?: "jarvis" }
  | { type: "token"; id: string; text: string }
  | { type: "reset"; id: string }
  | { type: "notice"; id: string; text: string }
  | { type: "tool"; id: string; name: string; args: Record<string, unknown> }
  | { type: "sources"; id: string; items: Source[] }
  | ({ type: "card"; id: string } & Card)
  | { type: "done"; id: string; provider: string }
  | { type: "error"; id: string; message: string }
  | { type: "settings"; settings: Settings }
  | { type: "usage"; usage: Usage }
  | { type: "toast"; message: string; level: "info" | "success" | "error" }
  | { type: "level"; value: number }
  | { type: "dismiss" }
  | { type: "pong" };

export type HudMessage =
  | { type: "ask"; text: string }
  | { type: "memory.forget"; id: number }
  | { type: "cancel" }
  | { type: "listen" }
  | { type: "voice.sample" }
  | { type: "clap.test" }
  | { type: "booking.choose"; proposal: string; index: number }
  | { type: "booking.confirm"; proposal: string }
  | { type: "booking.cancel"; proposal: string }
  | { type: "hog.close"; offer: string }
  | { type: "hog.dismiss"; offer: string }
  | { type: "google.auth" }
  /** refocus: false when the user already moved to another app (don't pull them back). */
  | { type: "window.hide"; refocus?: boolean }
  /** The dock was clicked: grow back into the full window. */
  | { type: "window.show" }
  /** The dock's picture, drawn by the page (base64 RGBA, device pixels). */
  | { type: "dock.frame"; w: number; h: number; rgba: string }
  /** The dock's own close button: hide it until the next summon. */
  | { type: "window.away" }
  | { type: "ops.run"; job: "brief" | "summary" }
  | { type: "notify.test" }
  | { type: "settings.update"; patch: DeepPartial<Settings> }
  | { type: "history.clear" }
  | { type: "ping" };

export type DeepPartial<T> = {
  [K in keyof T]?: NonNullable<T[K]> extends object ? DeepPartial<NonNullable<T[K]>> : T[K];
};
