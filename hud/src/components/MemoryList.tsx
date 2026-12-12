import type { Memory } from "../lib/protocol";

/** What you've asked Jarvis to remember. Stored only on this laptop; forget any line. */
export function MemoryList({ items, forget }: { items: Memory[]; forget: (id: number) => void }) {
  return (
    <div className="settings">
      <h3>Memory</h3>
      {items.length === 0 ? (
        <div className="empty-note">Nothing yet. Say "remember my passport expires in May".</div>
      ) : (
        <ul className="memories">
          {items.map((m) => (
            <li key={m.id} className="list-row">
              <span className="memory-text">{m.text}</span>
              <span className="memory-date mono">{m.ts.slice(0, 10)}</span>
              <button className="btn icon" onClick={() => forget(m.id)} aria-label={`Forget: ${m.text}`} title="Forget">
                ×
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="empty-note">Kept in Documents\Jarvis on this laptop. Only notes related to a question are sent to the model.</div>
    </div>
  );
}
