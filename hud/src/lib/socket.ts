import { useEffect, useRef, useState } from "react";
import type { CoreEvent, HudMessage } from "./protocol";

export const CORE_URL = import.meta.env.VITE_CORE_URL ?? "ws://127.0.0.1:8765/ws";

export type Connection = "connecting" | "open" | "closed";

/** One reconnecting WebSocket to the core. Backs off 0.5s → 5s. */
export function useCore(onEvent: (e: CoreEvent) => void) {
  const [status, setStatus] = useState<Connection>("connecting");
  const wsRef = useRef<WebSocket | null>(null);
  const handler = useRef(onEvent);
  handler.current = onEvent;

  useEffect(() => {
    let stopped = false;
    let retry = 500;
    let timer: number | undefined;
    let pinger: number | undefined;

    const connect = () => {
      setStatus("connecting");
      const ws = new WebSocket(CORE_URL);
      wsRef.current = ws;
      ws.onopen = () => {
        retry = 500;
        setStatus("open");
        pinger = window.setInterval(() => ws.send(JSON.stringify({ type: "ping" })), 25_000);
      };
      ws.onmessage = (m) => {
        try {
          handler.current(JSON.parse(m.data) as CoreEvent);
        } catch {
          /* ignore malformed frames */
        }
      };
      ws.onclose = () => {
        window.clearInterval(pinger);
        setStatus("closed");
        if (!stopped) {
          timer = window.setTimeout(connect, retry);
          retry = Math.min(retry * 2, 5000);
        }
      };
    };
    connect();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      window.clearInterval(pinger);
      wsRef.current?.close();
    };
  }, []);

  const send = (msg: HudMessage) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg));
  };

  return { status, send };
}
