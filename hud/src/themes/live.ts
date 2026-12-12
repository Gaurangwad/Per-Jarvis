/**
 * The live sky: where the sun or moon is right now, and today's real weather,
 * applied to a world. Solar maths runs here (from the location in settings), so
 * dawn, day, dusk and night still turn over offline; the core's `sky` event
 * adds rain, cloud, fog and storms.
 */

import type { Sky } from "../lib/protocol";
import { WORLDS, type World } from "./seasons";

const RAD = Math.PI / 180;
const DAY_MS = 86400000;
const J1970 = 2440588;
const J2000 = 2451545;

/** Sun altitude in degrees (the suncalc formulation, good to a fraction of a degree). */
export function sunAltitude(date: Date, lat: number, lon: number): number {
  const d = date.getTime() / DAY_MS - 0.5 + J1970 - J2000;
  const M = RAD * (357.5291 + 0.98560028 * d);
  const C = RAD * (1.9148 * Math.sin(M) + 0.02 * Math.sin(2 * M) + 0.0003 * Math.sin(3 * M));
  const L = M + C + RAD * 102.9372 + Math.PI;
  const e = RAD * 23.4397;
  const dec = Math.asin(Math.sin(e) * Math.sin(L));
  const ra = Math.atan2(Math.sin(L) * Math.cos(e), Math.cos(L));
  const H = RAD * (280.16 + 360.9856235 * d) + RAD * lon - ra;
  const phi = RAD * lat;
  return Math.asin(Math.sin(phi) * Math.sin(dec) + Math.cos(phi) * Math.cos(dec) * Math.cos(H)) / RAD;
}

/** 0 = new moon, 0.5 = full, back to 1. */
export function moonPhase(date: Date): number {
  const ref = Date.UTC(2000, 0, 6, 18, 14); // a known new moon
  const synodic = 29.530588853;
  const days = (date.getTime() - ref) / DAY_MS;
  return (((days / synodic) % 1) + 1) % 1;
}

export type Phase = "dawn" | "day" | "dusk" | "night";

export function phaseAt(date: Date, lat: number, lon: number): Phase {
  const alt = sunAltitude(date, lat, lon);
  if (alt >= 8) return "day";
  if (alt >= -8) return date.getHours() < 12 ? "dawn" : "dusk";
  return "night";
}

/** Fraction through today's daylight (0 at sunrise, 1 at sunset), or through the night. */
function arcFraction(date: Date, lat: number, lon: number, day: boolean): number {
  // Walk the day in 10-minute steps to find this arc's start and end. Cheap enough
  // for a once-every-few-minutes call, and needs no sunrise equation.
  const step = 10 * 60000;
  const up = (t: number) => sunAltitude(new Date(t), lat, lon) > -0.83;
  const now = date.getTime();
  let a = now;
  let b = now;
  for (let i = 0; i < 160 && up(a - step) === day; i++) a -= step;
  for (let i = 0; i < 160 && up(b + step) === day; i++) b += step;
  return b > a ? (now - a) / (b - a) : 0.5;
}

/** The default desert by time of day. Seasonal and event worlds keep their own sky. */
const DESERT: Record<Phase, World> = {
  dawn: {
    ...WORLDS.sandstorm, id: "desert", palette: "desert-dawn", name: "Desert dawn", tagline: "The desert is waking up.",
    sky: ["#1b2140", "#7a5a7a", "#f0a273"],
    light: { x: 0.14, y: 0.2, r: 34, color: "#ffd9a8", halo: "rgba(255,170,120,0.4)" },
    stars: 30, dunes: ["#b7714a", "#8f5335", "#663822"], front: ["#4d2817", "#1d0d06"],
    crest: "rgba(255,200,160,0.5)", haze: "rgba(250,170,130,0.32)",
  },
  day: {
    ...WORLDS.sandstorm, id: "desert", palette: "desert-day", name: "Desert day", tagline: "Not a cloud. Not a worm. Yet.",
    sky: ["#3f86c9", "#93c4ea", "#f1dfb8"],
    light: { x: 0.8, y: 0.1, r: 30, color: "#fffaf0", halo: "rgba(255,248,220,0.55)" },
    stars: 0, dunes: ["#e2b679", "#cf9a5a", "#b47c3d"], front: ["#9a6630", "#5f3b17"],
    crest: "rgba(255,240,210,0.7)", haze: "rgba(255,245,225,0.5)",
  },
  dusk: { ...WORLDS.sandstorm, id: "desert", palette: "sandstorm" },
  night: {
    ...WORLDS.sandstorm, id: "desert", palette: "desert-night", name: "Desert night", tagline: "Quiet out there. Mostly.",
    sky: ["#03050d", "#0c1530", "#253457"],
    light: { x: 0.8, y: 0.16, r: 24, color: "#f3f1e6", halo: "rgba(190,200,255,0.2)" },
    stars: 200, dunes: ["#3c4566", "#2a3150", "#1b2038"], front: ["#151a2c", "#05070e"],
    crest: "rgba(200,215,255,0.35)", haze: "rgba(120,140,200,0.18)",
  },
};

export interface Place {
  lat: number;
  lon: number;
}

/** A world as it should look right now: time of day for the desert, real weather for all. */
export function liveWorld(base: World, now: Date, place: Place, sky: Sky | null): World {
  let w = base;
  if (base.id === "desert") {
    const phase = phaseAt(now, place.lat, place.lon);
    w = { ...DESERT[phase] };
    // The sun (or moon) crosses the top of the window over its arc, highest at the middle.
    const f = arcFraction(now, place.lat, place.lon, phase !== "night");
    w.light = { ...w.light, x: 0.12 + 0.76 * f, y: 0.2 - 0.11 * Math.sin(Math.PI * f) };
    if (phase === "night") w.moon = moonPhase(now);
  }
  if (!sky) return w;
  const c = sky.conditions;
  const overlay: NonNullable<World["overlay"]> = {
    rain: c === "rain" || c === "storm",
    storm: c === "storm",
    cloud: { storm: 0.95, rain: 0.75, overcast: 0.85, cloudy: 0.45, fog: 0.3, snow: 0.7 }[c as string]
      ?? Math.min(0.35, (sky.cloud ?? 0) / 200),
    fog: c === "fog",
  };
  // Wet sand doesn't blow; festival weather (snow, lanterns, kites...) carries on.
  const weather = overlay.rain && w.weather === "sand" ? "none" : w.weather;
  // Under heavy cloud the sun or moon is only a glow.
  const light = overlay.cloud >= 0.7 ? { ...w.light, r: 0 } : w.light;
  return { ...w, weather, overlay, light, stars: Math.round(w.stars * (1 - overlay.cloud)) };
}
