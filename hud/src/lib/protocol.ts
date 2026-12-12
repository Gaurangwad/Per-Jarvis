// Mirrors the event list at the top of core/jarvis/server.py.

export type OrbState = "idle" | "listening" | "thinking" | "speaking";
export type ThemeName =
  | "auto" // follows the season (hud/src/themes/seasons.ts)
  | "sandstorm" | "winter-dunes" | "new-year" | "kite-skies" | "holi" | "monsoon" | "diwali"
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
  persona: { wit: boolean; sarcasm?: "off" | "sometimes" | "often" };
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
    [k: string]: unknown;
  };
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
    }
  | { type: "summon"; via: "hotkey" | "clap" | "api" }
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
  | { type: "cancel" }
  | { type: "listen" }
  | { type: "voice.sample" }
  | { type: "booking.choose"; proposal: string; index: number }
  | { type: "booking.confirm"; proposal: string }
  | { type: "booking.cancel"; proposal: string }
  | { type: "google.auth" }
  /** refocus: false when the user already moved to another app (don't pull them back). */
  | { type: "window.hide"; refocus?: boolean }
  | { type: "ops.run"; job: "brief" | "summary" }
  | { type: "notify.test" }
  | { type: "settings.update"; patch: DeepPartial<Settings> }
  | { type: "history.clear" }
  | { type: "ping" };

export type DeepPartial<T> = { [K in keyof T]?: T[K] extends object ? DeepPartial<T[K]> : T[K] };
