/**
 * One world, many seasons.
 *
 * Jarvis lives in a desert at dusk. Through the year the calendar re-dresses that
 * world: snow on the dunes at Christmas, fireworks at New Year, kites for Makar
 * Sankranti, colour for Holi, rain in the monsoon, lanterns for Diwali. With the
 * theme set to "auto" (the default) the season is picked from today's date; any
 * world can also be chosen by hand in settings.
 *
 * New seasons ship with app updates: add a World and a Season row here.
 * Lunar festivals move every year, so their dates are listed per year; check them
 * against the official calendar before adding a new year.
 */

import type { ThemeName } from "../lib/protocol";

export type Weather = "sand" | "snow" | "rain" | "lanterns" | "kites" | "colour" | "fireworks" | "none";

export interface World {
  id: ThemeName;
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
}

export const WORLDS: Record<string, World> = {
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
  "sandstorm", "winter-dunes", "new-year", "kite-skies", "holi", "monsoon", "diwali",
  "arc-reactor", "mark-42", "stealth", "daylight",
];

interface Season {
  theme: ThemeName;
  /** Inclusive month-day ranges ("MM-DD"), every year unless `year` is set. */
  from: string;
  to: string;
  year?: number;
}

// First match wins, so the short, specific seasons come first.
const SEASONS: Season[] = [
  { theme: "new-year", from: "12-31", to: "12-31" },
  { theme: "new-year", from: "01-01", to: "01-01" },
  { theme: "winter-dunes", from: "12-20", to: "12-30" },
  { theme: "kite-skies", from: "01-13", to: "01-16" },
  // Holi (Rangwali Holi and the eve before), by year.
  { theme: "holi", from: "03-21", to: "03-22", year: 2027 },
  { theme: "holi", from: "03-10", to: "03-11", year: 2028 },
  // Diwali (Dhanteras to Bhai Dooj, roughly), by year.
  { theme: "diwali", from: "10-27", to: "11-01", year: 2027 },
  { theme: "diwali", from: "10-15", to: "10-20", year: 2028 },
  { theme: "monsoon", from: "06-15", to: "09-15" },
];

export const DEFAULT_WORLD: ThemeName = "sandstorm";

export function seasonFor(date: Date): ThemeName {
  const md = `${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
  const hit = SEASONS.find((s) => (!s.year || s.year === date.getFullYear()) && md >= s.from && md <= s.to);
  return hit ? hit.theme : DEFAULT_WORLD;
}

/** The theme setting ("auto" or a world id) resolved to a world. */
export function resolveWorld(theme: string | undefined, now = new Date()): World {
  const id = !theme || theme === "auto" ? seasonFor(now) : theme;
  return WORLDS[id] ?? WORLDS[DEFAULT_WORLD];
}
