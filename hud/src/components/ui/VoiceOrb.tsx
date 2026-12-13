import { useEffect, useRef } from "react";

/**
 * VoiceOrb: a grainy liquid sphere whose surface churns and whose outline
 * swells with activity (0..1). WebGL, one small canvas, drawn on animation
 * frames only while mounted and visible; one still frame with reduced motion.
 *
 * ThinkingOrb is the chat's "thinking" mark: the same orb, breathing on a
 * slow, uneven rhythm while Jarvis works out an answer. The sandworm's maw
 * stays the creature; this is only the message-level indicator.
 */

export type VoiceOrbProps = {
  /** 0..1, or a function read every frame (no React re-renders). */
  activity?: number | (() => number);
  /** Base pigment, highlight and shadow, as #RGB or #RRGGBB. */
  colors?: readonly [string, string, string];
  /** Pause the material, keeping the current surface. */
  active?: boolean;
  speed?: number;
  /** CSS px. */
  size?: number;
  className?: string;
  "aria-label"?: string;
};

const DEFAULT_COLORS = ["#e8754d", "#ffe0ac", "#346b52"] as const;

const VS = `
attribute vec2 position;
void main() { gl_Position = vec4(position, 0.0, 1.0); }
`;

const FS = `
precision highp float;
uniform float u_time;
uniform float u_act;
uniform vec2 u_res;
uniform vec3 u_base;
uniform vec3 u_hi;
uniform vec3 u_shadow;

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453123); }
float noise(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x),
             mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x), u.y);
}
float fbm(vec2 p) {
  float v = 0.0, a = 0.5;
  for (int i = 0; i < 4; i++) { v += a * noise(p); p = p * 2.03 + 11.7; a *= 0.5; }
  return v;
}

void main() {
  vec2 p = (gl_FragCoord.xy * 2.0 - u_res) / u_res.y;
  float t = u_time;
  float ang = atan(p.y, p.x);
  // The silhouette: a soft wobble that grows with activity.
  float wob = 0.03 * sin(3.0 * ang + t * 1.7) + 0.022 * sin(5.0 * ang - t * 2.3) + 0.015 * sin(2.0 * ang + t * 0.9);
  float R = 0.82 + wob * (0.35 + u_act * 1.7) + u_act * 0.035;
  float d = length(p);
  float aa = 3.0 / u_res.y;
  float mask = smoothstep(R, R - aa, d);
  vec2 q = p / R;
  float z = sqrt(max(0.0, 1.0 - dot(q, q)));
  vec3 n = normalize(vec3(q, z));
  // Liquid: domain-warped noise flowing across the surface, faster when active.
  vec2 w = q * 1.7 + vec2(t * 0.11, -t * 0.08);
  float warp = fbm(w * 1.3 + vec2(t * 0.2, t * 0.13) + u_act * 1.5);
  float f = fbm(w + warp * (1.2 + u_act));
  vec3 col = mix(u_shadow, u_base, smoothstep(0.28, 0.66, f));
  col = mix(col, u_hi, smoothstep(0.6, 0.92, f + n.y * 0.22));
  // Light from the upper left, a wet highlight, darker toward the rim.
  vec3 L = normalize(vec3(-0.45, 0.55, 0.75));
  col *= 0.55 + 0.6 * clamp(dot(n, L), 0.0, 1.0);
  float spec = pow(clamp(dot(reflect(-L, n), vec3(0.0, 0.0, 1.0)), 0.0, 1.0), 22.0);
  col += u_hi * spec * 0.35;
  col *= mix(0.62, 1.0, z);
  // Grain.
  col += (hash(gl_FragCoord.xy + fract(t * 7.0) * 97.0) - 0.5) * 0.09;
  gl_FragColor = vec4(clamp(col, 0.0, 1.0) * mask, mask);
}
`;

function rgb(hex: string): [number, number, number] {
  const h = hex.replace("#", "");
  const full = h.length === 3 ? h.split("").map((c) => c + c).join("") : h.slice(0, 6);
  const n = parseInt(full, 16);
  return Number.isFinite(n) ? [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255] : [0.5, 0.5, 0.5];
}

const clamp01 = (v: number) => (Number.isFinite(v) ? Math.max(0, Math.min(1, v)) : 0);

export function VoiceOrb({
  activity = 0,
  colors = DEFAULT_COLORS,
  active = true,
  speed = 1,
  size = 64,
  className,
  "aria-label": label,
}: VoiceOrbProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const latest = useRef({ activity, colors, active, speed });
  latest.current = { activity, colors, active, speed };

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = canvas.height = Math.round(size * dpr);
    const gl = canvas.getContext("webgl", { premultipliedAlpha: true, alpha: true, antialias: false });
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
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.clearColor(0, 0, 0, 0);
    const u = (name: string) => gl.getUniformLocation(program, name);
    const uTime = u("u_time"), uAct = u("u_act"), uRes = u("u_res"), uBase = u("u_base"), uHi = u("u_hi"), uShadow = u("u_shadow");

    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let raf = 0;
    let last = performance.now();
    let clock = 3;
    // Spring-smoothed activity (stiffness 120, damping 16): voice-like input never jitters.
    let x = 0, v = 0;
    const frame = (now: number) => {
      const dt = Math.min((now - last) / 1000, 1 / 20);
      last = now;
      const cur = latest.current;
      const raw = typeof cur.activity === "function" ? cur.activity() : cur.activity;
      const target = cur.active && !reduced ? clamp01(raw) : 0;
      v += (-120 * (x - target) - 16 * v) * dt;
      x += v * dt;
      if (cur.active && !reduced) clock += dt * Math.max(0, cur.speed) * (0.6 + x * 1.4);
      const [b, h, s] = cur.colors;
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.uniform1f(uTime, clock);
      gl.uniform1f(uAct, clamp01(x));
      gl.uniform2f(uRes, canvas.width, canvas.height);
      gl.uniform3fv(uBase, rgb(b));
      gl.uniform3fv(uHi, rgb(h));
      gl.uniform3fv(uShadow, rgb(s));
      gl.drawArrays(gl.TRIANGLES, 0, 6);
      // The whole orb lifts and widens a touch on loud moments (transform only).
      if (wrapRef.current) {
        const a = clamp01(x);
        wrapRef.current.style.transform = `translate3d(0, ${(-a * 2).toFixed(2)}px, 0) scale(${(1 + a * 0.04).toFixed(3)}, ${(1 - a * 0.018).toFixed(3)})`;
      }
      if (!reduced) raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
    return () => {
      cancelAnimationFrame(raf);
      gl.deleteBuffer(buffer);
      gl.deleteProgram(program);
    };
  }, [size]);

  return (
    <div
      className={`voice-orb${className ? ` ${className}` : ""}`}
      role="img"
      aria-label={label}
      aria-hidden={label ? undefined : true}
      style={{ width: size, height: size }}
    >
      <div ref={wrapRef} className="voice-orb-body">
        <canvas ref={canvasRef} style={{ width: size, height: size }} />
      </div>
    </div>
  );
}

/** Thinking: slow swells with a little unevenness, like someone mulling it over. */
export function ThinkingOrb({ size = 34, colors }: { size?: number; colors?: VoiceOrbProps["colors"] }) {
  const began = useRef(performance.now());
  const activity = () => {
    const t = (performance.now() - began.current) / 1000;
    const swell = 0.5 + 0.5 * Math.sin(t * 1.6);
    const flicker = Math.max(0, Math.sin(t * 5.3 + Math.sin(t * 1.1) * 2));
    return 0.12 + swell * 0.28 + flicker ** 3 * 0.25;
  };
  return <VoiceOrb size={size} activity={activity} colors={colors} aria-label="Thinking" />;
}

export default VoiceOrb;
