import type { Card, Source, WeatherData } from "../lib/protocol";
import { openExternal } from "../lib/tauri";

export function SourceChips({ sources }: { sources: Source[] }) {
  if (!sources.length) return null;
  return (
    <div className="chips">
      {sources.slice(0, 6).map((s) => (
        <button key={s.url} className="chip" title={s.url} onClick={() => openExternal(s.url)}>
          {hostname(s.url)}
        </button>
      ))}
    </div>
  );
}

function hostname(url: string) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

function WeatherCard({ data }: { data: WeatherData }) {
  return (
    <div className="card weather">
      <div className="temp mono">{data.temperature}°</div>
      <div className="cond">{data.conditions}</div>
      <div className="sub">
        {data.location} · <span className="mono">H {data.high}° L {data.low}°</span> · feels{" "}
        <span className="mono">{data.feels_like}°</span>
      </div>
      <div className="rain">
        {data.rain_chance > 0 ? (
          <>
            <span className="mono">{data.rain_chance}%</span> chance of rain
            {data.rain_time ? ` around ${data.rain_time}` : ""}
            {data.umbrella ? ", carry an umbrella." : "."}
          </>
        ) : (
          "No rain expected today."
        )}
      </div>
    </div>
  );
}

export function Cards({ cards }: { cards: Card[] }) {
  if (!cards.length) return null;
  return (
    <div className="cards">
      {cards.map((c, i) =>
        c.kind === "weather" ? <WeatherCard key={i} data={c.data as WeatherData} /> : null,
      )}
    </div>
  );
}
