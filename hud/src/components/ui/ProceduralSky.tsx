import { useEffect, useRef } from "react";
import type { World } from "../../themes/seasons";

/**
 * The sky: a WebGL field of slow topographic lines and sand-ripple drift, in
 * deep space blue with neon contour lines. It sits behind the Scene, whose own
 * sky is left clear, so the moon, stars, dunes, walkers, craft and weather all
 * draw over it unchanged.
 *
 * Night worlds use the neon palette as designed; bright worlds tint it from
 * their own sky so noon still reads as day. 30 fps at CSS resolution, paused
 * when docked or hidden; one still frame with reduced motion.
 */

const VS = `
attribute vec2 position;
void main() { gl_Position = vec4(position, 0.0, 1.0); }
`;

const FS = `
precision highp float;
uniform float u_time;
uniform vec2 u_resolution;
uniform vec3 u_base;
uniform vec3 u_accent;
uniform vec3 u_neon;

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453123); }
float noise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x),
             mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x), u.y);
}

void main() {
  vec2 uv = (gl_FragCoord.xy * 2.0 - u_resolution.xy) / min(u_resolution.x, u_resolution.y);
  // Ground perspective, receding toward the horizon.
  float depth = 1.0 / (uv.y + 1.15);
  vec2 gridUv = vec2(uv.x * depth, depth + u_time * 0.15);
  float n = noise(gridUv * 3.5);
  float ripples = sin(gridUv.y * 18.0 + n * 8.0 + u_time * 0.5);
  float topoLine = smoothstep(0.03, 0.0, abs(ripples));
  vec3 col = mix(u_base, u_accent, n * 0.6);
  col += topoLine * u_neon * depth * 0.4;
  float fade = smoothstep(0.1, -1.0, uv.y);
  col *= (1.0 - length(uv) * 0.45) * (1.0 - fade);
  // Keep the deepest shadows from crushing to black: the base colour shows through.
  col = max(col, u_base * 0.6);
  gl_FragColor = vec4(col, 1.0);
}
`;

const NIGHT = { base: [0.04, 0.03, 0.12], accent: [0.1, 0.3, 0.8], neon: [0.6, 0.2, 1.0] };

function rgb(hex: string): [number, number, number] {
  const h = hex.replace("#", "");
  const full = h.length === 3 ? h.split("").map((c) => c + c).join("") : h.slice(0, 6);
  const n = parseInt(full, 16);
  return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
}
const lum = ([r, g, b]: number[]) => 0.2126 * r + 0.7152 * g + 0.0722 * b;
const mix = (a: number[], b: number[], t: number) => a.map((v, i) => v + (b[i] - v) * t);

/** The palette for a world: the neon night as designed, tinted from the sky by day. */
export function skyColors(world: World): { base: number[]; accent: number[]; neon: number[] } {
  const top = world.sky[0].startsWith("#") ? rgb(world.sky[0]) : [0, 0, 0];
  const mid = world.sky[1].startsWith("#") ? rgb(world.sky[1]) : top;
  if (lum(top) < 0.2) return NIGHT;
  return { base: mix(top, NIGHT.base, 0.15), accent: mix(mid, NIGHT.accent, 0.2), neon: mix([1, 1, 1], NIGHT.neon, 0.4) };
}

export function ProceduralSky({ world, paused = false }: { world: World; paused?: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const colors = useRef(skyColors(world));
  colors.current = skyColors(world);
  const draw = useRef<(() => void) | null>(null);
  const kick = useRef<(() => void) | null>(null);
  const pausedRef = useRef(paused);
  pausedRef.current = paused;

  useEffect(() => {
    draw.current?.(); // a new world repaints at once, even when paused
  }, [world]);

  useEffect(() => {
    if (!paused) kick.current?.(); // shown again: resume
  }, [paused]);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const gl = canvas.getContext("webgl", { antialias: false, alpha: false, powerPreference: "low-power" });
    if (!gl) return;
    const shader = (type: number, src: string) => {
      const s = gl.createShader(type)!;
      gl.shaderSource(s, src);
      gl.compileShader(s);
      return s;
    };
    const program = gl.createProgram()!;
    gl.attachShader(program, shader(gl.VERTEX_SHADER, VS));
    gl.attachShader(program, shader(gl.FRAGMENT_SHADER, FS));
    gl.linkProgram(program);
    gl.useProgram(program);
    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]), gl.STATIC_DRAW);
    const pos = gl.getAttribLocation(program, "position");
    gl.enableVertexAttribArray(pos);
    gl.vertexAttribPointer(pos, 2, gl.FLOAT, false, 0, 0);
    const u = (name: string) => gl.getUniformLocation(program, name);
    const uTime = u("u_time"), uRes = u("u_resolution"), uBase = u("u_base"), uAccent = u("u_accent"), uNeon = u("u_neon");

    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const began = performance.now();
    const paint = () => {
      const w = window.innerWidth, h = window.innerHeight;
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
        gl.viewport(0, 0, w, h);
      }
      const c = colors.current;
      gl.uniform1f(uTime, reduced ? 12 : (performance.now() - began) / 1000);
      gl.uniform2f(uRes, w, h);
      gl.uniform3fv(uBase, c.base);
      gl.uniform3fv(uAccent, c.accent);
      gl.uniform3fv(uNeon, c.neon);
      gl.drawArrays(gl.TRIANGLES, 0, 6);
    };
    draw.current = paint;

    let timer = 0;
    const loop = () => {
      window.clearTimeout(timer);
      paint();
      if (!reduced && !pausedRef.current && !document.hidden) timer = window.setTimeout(loop, 1000 / 30);
    };
    kick.current = loop;
    loop();
    const onVis = () => {
      window.clearTimeout(timer);
      if (!document.hidden) loop();
    };
    const onResize = () => paint();
    document.addEventListener("visibilitychange", onVis);
    window.addEventListener("resize", onResize);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVis);
      window.removeEventListener("resize", onResize);
      draw.current = null;
      kick.current = null;
      // Free the GPU objects but keep the context: React's dev double-mount
      // reuses this canvas, and a lost context never comes back.
      gl.deleteBuffer(buffer);
      gl.deleteProgram(program);
    };
  }, []);

  return <canvas className="sky-shader" ref={ref} aria-hidden />;
}
