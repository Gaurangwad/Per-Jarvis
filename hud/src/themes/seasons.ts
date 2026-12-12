/**
 * One world, many seasons.
 *
 * Jarvis lives in a desert at dusk. Through the year the calendar re-dresses that
 * world: snow on the dunes at Christmas, fireworks at New Year, kites for Makar
 * Sankranti, colour for Holi, rain in the monsoon, lanterns for Diwali. With the
 * theme set to "auto" (the default) the season is picked from today's date; any
 * world can also be chosen by hand in settings.
 *
 * The dates live in themes/calendar.json, which ships with each self-update:
 * add an event there (and a World here for a new look). Lunar festivals move
 * every year, so their dates are listed per year; check them against the
 * official calendar before adding a new year.
 */

import type { ThemeName } from "../lib/protocol";

export type Weather =
  | "sand" | "snow" | "rain" | "lanterns" | "kites" | "colour" | "fireworks"
  | "floodlights" | "confetti" | "launch" | "none";

export interface World {
  id: ThemeName;
  /** Which token set (data-theme) dresses the UI; defaults to the id. */
  palette?: string;
  name: string;
  /** A quiet second line under the greeting. */
  tagline: string;
  /** Sky gradient: top, middle, horizon. */
  sky: [string, string, string];
  /** Sun or moon: position as a fraction of the window, radius in px. Keep it in an
   *  upper corner (y <= 0.2): the middle band of the window belongs to the words. */
  light: { x: number; y: number; r: number; color: string; halo: string };
  stars: number;
  /** Dune layers back to front (drawn on the canvas), then the foreground dune: crest, base. */
  dunes: [string, string, string];
  front: [string, string];
  /** Light catching the foreground crest (snow caps are a bright crest). */
  crest: string;
  haze: string;
  weather: Weather;
  /** Warm lights twinkling on a far dune: a camp, a village, diyas. */
  lights?: string;
  /** Snow on the maw's lip. */
  frost?: boolean;
  /** Moon phase (0 new, 0.5 full) when the light is the moon; set by the live sky. */
  moon?: number;
  /** Real weather laid over the world (themes/live.ts). */
  overlay?: { rain: boolean; storm: boolean; cloud: number; fog: boolean };
  /** A dust storm, 0..1: denser, slower sand and a drifting veil (focus mode). */
  storm?: number;
}

/** Focus mode: the world gives way to a slow sandstorm until time's up. */
export function focusWorld(until: Date, now: Date): World {
  const left = Math.max(1, Math.round((until.getTime() - now.getTime()) / 60000));
  const clock = until.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const base = WORLDS.sandstorm;
  return {
    ...base,
    name: `Focus · ${left} min`,
    tagline: `Alerts are muted. The storm clears at ${clock}.`,
    light: { ...base.light, r: 20, halo: "rgba(255,160,90,0.5)" },
    stars: 0,
    storm: 1,
  };
}

export const WORLDS: Record<string, World> = {
  // Placeholder look; themes/live.ts swaps in dawn, day, dusk or night.
  desert: {
    id: "desert",
    palette: "sandstorm",
    name: "Live desert",
    tagline: "The desert is listening.",
    sky: ["#120a07", "#4a2614", "#c27238"],
    light: { x: 0.82, y: 0.17, r: 34, color: "#ffcf8a", halo: "rgba(255,150,70,0.38)" },
    stars: 36,
    dunes: ["#8c4b24", "#69361a", "#4a240f"],
    front: ["#3d1d0c", "#170904"],
    crest: "rgba(255,186,120,0.45)",
    haze: "rgba(226,140,72,0.30)",
    weather: "sand",
  },
  sandstorm: {
    id: "sandstorm",
    name: "Desert dusk",
    tagline: "The desert is listening.",
    sky: ["#120a07", "#4a2614", "#c27238"],
    light: { x: 0.82, y: 0.17, r: 34, color: "#ffcf8a", halo: "rgba(255,150,70,0.38)" },
    stars: 36,
    dunes: ["#8c4b24", "#69361a", "#4a240f"],
    front: ["#3d1d0c", "#170904"],
    crest: "rgba(255,186,120,0.45)",
    haze: "rgba(226,140,72,0.30)",
    weather: "sand",
  },
  "winter-dunes": {
    id: "winter-dunes",
    name: "Snow dunes",
    tagline: "Snow on the dunes. Merry Christmas.",
    sky: ["#060a16", "#142140", "#3a5079"],
    light: { x: 0.76, y: 0.2, r: 26, color: "#eef3ff", halo: "rgba(170,195,255,0.28)" },
    stars: 170,
    dunes: ["#6f82aa", "#52648d", "#36466e"],
    front: ["#d7e2f5", "#7486b0"],
    crest: "rgba(255,255,255,0.95)",
    haze: "rgba(150,175,230,0.22)",
    weather: "snow",
    lights: "#ffc46b",
    frost: true,
  },
  "new-year": {
    id: "new-year",
    name: "New Year's Eve",
    tagline: "Happy New Year.",
    sky: ["#04060f", "#10173a", "#2c3a6a"],
    light: { x: 0.2, y: 0.18, r: 18, color: "#f4f1ff", halo: "rgba(190,180,255,0.22)" },
    stars: 150,
    dunes: ["#5d6c97", "#444f7a", "#2d3659"],
    front: ["#c3cfe8", "#646f99"],
    crest: "rgba(255,255,255,0.9)",
    haze: "rgba(140,150,230,0.2)",
    weather: "fireworks",
    lights: "#ffd27a",
    frost: true,
  },
  "kite-skies": {
    id: "kite-skies",
    name: "Kite skies",
    tagline: "Happy Makar Sankranti.",
    sky: ["#2f7fc8", "#86c1ec", "#f3d8a6"],
    light: { x: 0.8, y: 0.16, r: 34, color: "#fff7df", halo: "rgba(255,240,190,0.5)" },
    stars: 0,
    dunes: ["#e3ad63", "#cc8e47", "#ad7032"],
    front: ["#93602b", "#5e3a16"],
    crest: "rgba(255,232,180,0.6)",
    haze: "rgba(255,236,200,0.45)",
    weather: "kites",
  },
  holi: {
    id: "holi",
    name: "Holi",
    tagline: "Happy Holi.",
    sky: ["#1b0d28", "#6b2a68", "#e5748a"],
    light: { x: 0.82, y: 0.17, r: 32, color: "#ffd3a0", halo: "rgba(255,120,150,0.35)" },
    stars: 20,
    dunes: ["#b75a6e", "#8c3f5c", "#5c2643"],
    front: ["#43172f", "#1a0812"],
    crest: "rgba(255,170,190,0.5)",
    haze: "rgba(240,120,160,0.3)",
    weather: "colour",
  },
  monsoon: {
    id: "monsoon",
    name: "Monsoon",
    tagline: "Rain on the dunes.",
    sky: ["#0c1216", "#26343c", "#5a737b"],
    light: { x: 0.3, y: 0.24, r: 0, color: "#d8e6ea", halo: "rgba(170,200,210,0.12)" },
    stars: 0,
    dunes: ["#5d6a5e", "#465247", "#313b33"],
    front: ["#2a3029", "#0f1310"],
    crest: "rgba(190,215,205,0.35)",
    haze: "rgba(150,180,185,0.3)",
    weather: "rain",
  },
  diwali: {
    id: "diwali",
    name: "Diwali",
    tagline: "Happy Diwali.",
    sky: ["#05051a", "#191241", "#47283a"],
    light: { x: 0.8, y: 0.2, r: 0, color: "#fff", halo: "rgba(255,170,90,0.18)" },
    stars: 120,
    dunes: ["#5a3a4a", "#3f2738", "#2a1828"],
    front: ["#24121f", "#0b050a"],
    crest: "rgba(255,190,110,0.45)",
    haze: "rgba(255,150,80,0.2)",
    weather: "lanterns",
    lights: "#ffb347",
  },
  "match-day": {
    id: "match-day",
    name: "Match day",
    tagline: "Match day.",
    sky: ["#030814", "#0b1d3d", "#1d3e73"],
    light: { x: 0.18, y: 0.16, r: 20, color: "#f2f4ff", halo: "rgba(170,190,255,0.2)" },
    stars: 60,
    dunes: ["#26406b", "#1a2f52", "#11203a"],
    front: ["#0e1a2e", "#03060c"],
    crest: "rgba(150,200,255,0.5)",
    haze: "rgba(110,160,255,0.3)",
    weather: "floodlights",
    lights: "#9fd0ff",
  },
  birthday: {
    id: "birthday",
    name: "Your birthday",
    tagline: "Happy birthday. The worm got you nothing; it's a worm.",
    sky: ["#1a0f2e", "#5b2c6f", "#e0846e"],
    light: { x: 0.82, y: 0.17, r: 32, color: "#ffd8a8", halo: "rgba(255,150,170,0.35)" },
    stars: 40,
    dunes: ["#b56a62", "#8c4a52", "#5e2f3d"],
    front: ["#3f1c2a", "#160810"],
    crest: "rgba(255,200,190,0.5)",
    haze: "rgba(240,140,150,0.3)",
    weather: "confetti",
  },
  launch: {
    id: "launch",
    name: "Launch day",
    tagline: "Something is going up today.",
    sky: ["#02040b", "#0d1430", "#3a2d4f"],
    light: { x: 0.8, y: 0.16, r: 0, color: "#fff", halo: "rgba(255,190,120,0.15)" },
    stars: 180,
    dunes: ["#4a3d4a", "#352b38", "#221b26"],
    front: ["#1a141d", "#060407"],
    crest: "rgba(255,200,150,0.4)",
    haze: "rgba(255,170,110,0.2)",
    weather: "launch",
  },
  "arc-reactor": {
    id: "arc-reactor",
    name: "Night dunes",
    tagline: "All systems nominal.",
    sky: ["#03070f", "#0b1a2e", "#1f3b57"],
    light: { x: 0.74, y: 0.22, r: 24, color: "#dff6ff", halo: "rgba(120,210,255,0.25)" },
    stars: 150,
    dunes: ["#244a66", "#183650", "#0f2438"],
    front: ["#0d1c2b", "#040a11"],
    crest: "rgba(140,220,255,0.45)",
    haze: "rgba(90,170,220,0.2)",
    weather: "sand",
  },
  "mark-42": {
    id: "mark-42",
    name: "Crimson dusk",
    tagline: "Suit up.",
    sky: ["#14060a", "#4b1219", "#b4462c"],
    light: { x: 0.18, y: 0.17, r: 32, color: "#ffd58a", halo: "rgba(255,120,60,0.4)" },
    stars: 24,
    dunes: ["#8a2f22", "#651d18", "#441110"],
    front: ["#330b0a", "#120303"],
    crest: "rgba(255,200,120,0.45)",
    haze: "rgba(230,110,60,0.3)",
    weather: "sand",
  },
  stealth: {
    id: "stealth",
    name: "Moonless",
    tagline: "Quiet mode.",
    sky: ["#030303", "#0d0d0e", "#232325"],
    light: { x: 0.5, y: 0.5, r: 0, color: "#fff", halo: "rgba(255,255,255,0.05)" },
    stars: 220,
    dunes: ["#2a2a2c", "#1c1c1e", "#121213"],
    front: ["#0d0d0e", "#030303"],
    crest: "rgba(255,255,255,0.18)",
    haze: "rgba(255,255,255,0.06)",
    weather: "none",
  },
  daylight: {
    id: "daylight",
    name: "Noon",
    tagline: "Clear skies.",
    sky: ["#7fb6e6", "#cfe4f4", "#f6e7c9"],
    light: { x: 0.78, y: 0.14, r: 32, color: "#fffdf2", halo: "rgba(255,250,220,0.55)" },
    stars: 0,
    dunes: ["#ecc893", "#dcae6f", "#c7924f"],
    front: ["#b07a3c", "#7c4f20"],
    crest: "rgba(255,245,215,0.7)",
    haze: "rgba(255,248,230,0.5)",
    weather: "sand",
  },
};

/** The worlds offered in settings, in order. "auto" resolves to one of these. */
export const WORLD_ORDER: ThemeName[] = [
  "desert", "sandstorm", "winter-dunes", "new-year", "kite-skies", "holi", "monsoon", "diwali",
  "match-day", "birthday", "launch",
  "arc-reactor", "mark-42", "stealth", "daylight",
];

import CALENDAR from "./calendar.json";

interface CalendarEvent {
  world: string;
  from?: string;
  to?: string;
  date?: string;
  name?: string;
  tagline?: string;
}

function inRange(e: CalendarEvent, date: Date): boolean {
  const y = date.getFullYear();
  const md = `${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
  const ymd = `${y}-${md}`;
  const from = e.date ?? e.from;
  const to = e.date ?? e.to ?? from;
  if (!from || !to) return false;
  if (from.length === 10) return ymd >= from && ymd <= to; // one year only
  return from <= to ? md >= from && md <= to : md >= from || md <= to; // wraps the new year
}

export const DEFAULT_WORLD: ThemeName = "desert";

/** Today's event, if any: your birthday first, then the calendar file. */
export function eventFor(date: Date, birthday?: string): CalendarEvent | null {
  if (birthday && /^\d{2}-\d{2}$/.test(birthday) && inRange({ world: "birthday", date: birthday }, date)) {
    return { world: "birthday" };
  }
  return (CALENDAR.events as CalendarEvent[]).find((e) => WORLDS[e.world] && inRange(e, date)) ?? null;
}

export function seasonFor(date: Date, birthday?: string): ThemeName {
  return (eventFor(date, birthday)?.world as ThemeName) ?? DEFAULT_WORLD;
}

/** The theme setting ("auto" or a world id) resolved to a world. */
export function resolveWorld(theme: string | undefined, now = new Date(), birthday?: string): World {
  if (theme && theme !== "auto") return WORLDS[theme] ?? WORLDS[DEFAULT_WORLD];
  const e = eventFor(now, birthday);
  const w = WORLDS[e?.world ?? DEFAULT_WORLD] ?? WORLDS[DEFAULT_WORLD];
  return e && (e.name || e.tagline) ? { ...w, name: e.name ?? w.name, tagline: e.tagline ?? w.tagline } : w;
}
