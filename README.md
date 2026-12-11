# Jarvis Jr. Pro Max

An always-on personal assistant for a Windows laptop. Two claps (or `Ctrl+Alt+J`) bring up a
glassy HUD; it answers anything with live web search, and over the coming phases it will look
after mail, calendar, weather and phone alerts. Everything runs on free tiers, open-source
libraries and local models (₹0/month).

```
core/   Python service: WebSocket on 127.0.0.1:8765, brain router, tools, hotkey
hud/    React + TypeScript HUD, in a Tauri 2 shell (transparent, frameless, always on top)
```

The core owns the mic, the brain and every tool. The HUD is a thin window that only shows what
the core sends over the WebSocket. The full event protocol is at the top of
[`core/jarvis/server.py`](core/jarvis/server.py).

## Status

| Phase | What | State |
|---|---|---|
| 1. Foundations | core + HUD skeleton, WebSocket link, secrets in Credential Manager | ✅ done |
| 2. Brain + HUD | Gemini → Groq → Ollama router, streaming, web search + read page, source chips, weather card | ✅ done (needs a key to try) |
| 3. Voice + clap | clap detector, Whisper, Kokoro / edge-tts, follow-up window, barge-in | ✅ done (verified with injected audio; see mic note) |
| 4. Mail + calendar | Google OAuth, email digest, free/busy booking | ⏳ next |
| 5. Daily ops | 10:00 weather brief, Telegram pushes, task log, nightly summary | — |
| 6. Customise + polish | full settings panel, voice picker, autostart | — |

Already there ahead of schedule: local commands (`vocal`, `text mode`, `wit on/off`,
`switch to Indian accent`, `new chat`), theme presets (Arc Reactor, Mark 42 Gold, Stealth,
Daylight), a daily per-provider usage counter, an answer cache, and the SQLite task log.

## Run it

Needs Python 3.12+ (3.14 works), [uv](https://docs.astral.sh/uv/) and Node 22+.

**1. Add at least one brain** (free, no card). Keys go to Windows Credential Manager, never
into this folder:

```powershell
cd core
uv sync
uv run python -m jarvis.secrets set GEMINI_API_KEY   # from aistudio.google.com, no billing linked
uv run python -m jarvis.secrets set GROQ_API_KEY     # optional fallback, console.groq.com
uv run python -m jarvis.secrets list
```

Or install [Ollama](https://ollama.com) and `ollama pull llama3.2:3b` for a fully local brain.

**2. Start the core** (keep it running):

```powershell
cd core
uv run python -m jarvis
```

Flags: `--no-voice` (no mic, clap or speech), `--no-hotkey`, `--debug`.

**3. Start the HUD** in a second terminal:

```powershell
cd hud
npm install
npm run dev
```

Open http://localhost:1420. `Ctrl+Alt+J` (handled by the core) summons the HUD and `Esc`
dismisses it. Try "what's the weather?" or "latest news on Chandrayaan".

## Voice

- **Double-clap** (two claps within ~0.8 s) opens the HUD and listens for a question. A third
  clap straight after cancels it. The **Mic** button in the HUD does the same without clapping.
- Say **"vocal"** (or "voice on") to have answers spoken, sentence by sentence as they stream;
  **"text mode"** turns it off. In voice mode Jarvis listens 8 s for a follow-up with no clap,
  and talking over an answer stops it and listens (barge-in; headphones help).
- **Accents:** "Jarvis, switch to Indian accent" (British, American, Indian, Chinese-accented),
  or in Settings, with a Play sample button. British and American use Kokoro (local); Indian and
  Hong Kong English use edge-tts (online), falling back to Kokoro offline.
- **Calibrate the clap** once for your room (stop the core first, it holds the mic):

  ```powershell
  cd core
  uv run python -m jarvis.audio.calibrate
  ```

  Then fine-tune with `behaviour.clap_sensitivity` (1–10) in `Documents\Jarvis\settings.json`.
- **First use downloads models** into `Documents\Jarvis\models`: Whisper `base.en` (~145 MB,
  Hugging Face) and Kokoro int8 + voices (~115 MB, kokoro-onnx GitHub releases). On this i5,
  Whisper takes ~1.2 s per question once loaded and Kokoro speaks faster than real time.
- Settings: `voice.stt` = `local` | `groq` (Groq's free Whisper, needs `GROQ_API_KEY`),
  `voice.stt_model` = `base.en` | `small.en`, `voice.kokoro_quality` = `int8` | `fp32`,
  `voice.barge_in`, `voice.input_device`.

**Mic check:** if clapping or speaking does nothing, make sure Windows lets desktop apps use
the mic: Settings → Privacy & security → Microphone → "Let desktop apps access your
microphone", and that the headset isn't muted.

**Tauri window** (once Rust is installed): `cd hud`, then run `npx tauri icon src-tauri/app-icon.svg`
once and `npm run tauri dev`.

### Windows Application Control note

On this laptop Smart App Control / Application Control blocks unsigned executables. That means:

- use `uv run python -m jarvis` and `uv run python -m pytest`, not the `jarvis.exe` /
  `pytest.exe` launchers;
- the venv uses the system Python (`C:\Python314`), because uv's downloaded Python is blocked;
- the Tauri CLI's native module is blocked, so the Tauri shell can't build here yet. A locally
  compiled (unsigned) HUD exe would likely be blocked too. Until that's sorted, the HUD runs in
  the browser.

## Tests

```powershell
cd core
uv run python -m pytest -q
cd ..\hud
npm run build
```

The core tests cover the clap detector (double clap, applause, speech rejection, cancel), speech endpointing, sentence chunking, provider fallback (429, mid-stream failure), the tool-call loop, the
cache, commands, weather parsing, the WebSocket round trip and the origin check.

## Privacy and safety

- The core binds to `127.0.0.1` only and refuses WebSocket connections from any origin except
  the HUD.
- Settings, history, the task log and daily summaries live in `Documents\Jarvis`
  (`JARVIS_DATA_DIR` overrides this).
- Secrets live in Windows Credential Manager via `keyring`.
- Later phases use least-privilege Google scopes (`gmail.readonly`, calendar events and
  free/busy), summarise email bodies with the local model by default, and never send mail.
  Booking a meeting always needs a "confirm".
