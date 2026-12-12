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
| 4. Mail + calendar | Google OAuth, email digest, free/busy booking with confirm | ✅ built (tested against a fake Google; needs your Google Cloud client to go live) |
| 5. Daily ops | 10:00 weather brief, Telegram pushes, task log, nightly summary | ✅ built (gate: the brief arrives on your phone; needs your Telegram bot) |
| 6. Customise + polish | full settings panel, voice picker, autostart | ⏳ next |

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

That's the developer setup. For everyday use, run it as a desktop app instead (next section).

## Run it as a desktop app

The core serves the built HUD itself and shows it in a Microsoft Edge app window: no address
bar, its own Edge profile (`Documents\Jarvis\shell`, separate from your browsing), and no
Node or dev server at run time. This stands in for the Tauri shell, which Application Control
blocks on this laptop (see the note below). Build the HUD once with `npm run build` in `hud/`
(the updater rebuilds it after that).

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-shortcuts.ps1   # adds a "Jarvis" desktop shortcut
```

- **Start**: double-click the shortcut (or run `scripts\start-jarvis.ps1`). The core starts
  hidden and opens the HUD at the bottom-centre of the screen. If Jarvis is already running,
  the shortcut just brings the HUD up.
- **Summon / dismiss**: `Ctrl+Alt+J` or a double clap shows it in front; `Esc`, an orb click or
  a third clap hides it, and the keyboard goes back to the app you were in. Closing the window
  is fine: the next summon reopens it.
- **Stop**: `scripts\stop-jarvis.ps1` (stops the core and closes only Jarvis's Edge window).
- **Start at sign-in** (optional): `scripts\install-shortcuts.ps1 -Startup`; undo with
  `-RemoveStartup`.
- **Logs**: `Documents\Jarvis\logs\core.log` and `update.log`.

### Self-update

Every fresh start first runs `scripts\update-jarvis.ps1`, which pulls new commits from
GitHub's `main` and rebuilds only what changed (`uv sync` if the Python dependencies changed,
`npm ci` / `npm run build` if the HUD changed). Run it by hand to update now: it restarts Jarvis
if it was running. While Jarvis runs, the core checks GitHub once a day and, when an update is
waiting, the next summon shows a one-time "update ready" toast.

It only ever fast-forwards and never discards anything. It skips, and logs why, when you're not
on `main`, when tracked files have local changes, when this copy has commits GitHub doesn't, or
when GitHub is unreachable. A failed update never stops Jarvis from starting.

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
  a signed Edge app window driven by the core (see "Run it as a desktop app").

## Mail + calendar (Google)

One-time setup in [Google Cloud Console](https://console.cloud.google.com/), signed in as you.
It's free; never add billing.

1. Create a project (e.g. "Jarvis"). **APIs & Services → Library**: enable **Gmail API**,
   **Google Calendar API** and **People API**.
2. **OAuth consent screen** (Google Auth Platform): User type **External**, publishing status
   **Testing**, and add yourself under **Test users**.
3. **Data access → Add scopes**: `gmail.readonly`, `calendar.events`, `calendar.freebusy`,
   `contacts.readonly`, `contacts.other.readonly`.
4. **Clients → Create client → Desktop app**. Download the JSON.
5. Save it into Credential Manager and sign in (a browser tab opens):

```powershell
cd core
uv run python -m jarvis.google.auth setup C:\Users\you\Downloads\client_secret_XXXX.json
```

Then delete the downloaded JSON. `... jarvis.google.auth status` checks the sign-in. Testing-mode
sign-ins expire every 7 days; Jarvis then shows a **Connect Google** button (also in Settings).

What it can do:

- "Summarise my email" / "check my email from the last 3 days": unread mail grouped into
  needs a reply / FYI / promotions. "Read the one from Priya": that thread, summarised.
- "What's next?": today's and tomorrow's events with **Join** links.
- "Schedule 30 minutes with Rahul this week": finds Rahul's address in your contacts, checks
  both calendars' free/busy inside working hours (09:30–18:30, Mon–Fri; change under
  `calendar` in `settings.json`), offers three spread-out slots, shows an invite card, and books
  **only when you say or click "confirm"**. If Rahul's calendar is private, you get a draft
  message with your free slots to send yourself.

Why contacts scopes: the plan lists only mail and calendar scopes, but finding "Rahul"'s email
address needs read-only contacts access. Without them, give an email address instead of a name.

## Daily ops: brief, summary, phone pushes

- **10:00 morning brief**: where you are (Windows location, then one OpenStreetMap lookup a
  day), the weather and peak chance of rain, your next three meetings and your unread count. It
  shows in the HUD, is spoken (if "Spoken" is on) and is pushed to your phone. Say "brief me" any
  time for the same thing on screen, without a push.
- **21:00 day summary**: the day's task log becomes `Documents\Jarvis\daily\YYYY-MM-DD.md`, with
  a short recap on top that is also pushed to your phone. Say "summarise my day" to write it now.
- **Pushes**: meeting booked (high priority), mail digest ready, brief, summary, and "Google
  sign-in expired" (at most once a day). Each kind can be turned off under Settings → Phone.
- If the laptop was asleep at 10:00, the brief still comes when the core is back within 4 hours.
  A summary missed overnight is written (without a push) the next time the core starts. Change
  the times, or turn either off, under Settings → Daily.

Location needs Settings → Privacy & security → Location → "Let desktop apps access your
location" turned on. Without it, Jarvis uses the fixed point under `location` in
`settings.json` (central Bengaluru). Set `location.auto` to `false` to never look it up.

### Telegram (main channel)

```powershell
cd core
uv run python -m jarvis.ops.notify telegram
```

It asks you to make a bot with **@BotFather** in Telegram (`/newbot`), paste its token (hidden
input), then send your new bot any message from your iPhone. It finds your chat id, saves both
to Credential Manager and sends you a "connected" message. `... notify test` sends a test push;
so does **Send test push** in Settings.

### ntfy (backup)

```powershell
uv run python -m jarvis.ops.notify ntfy
```

This makes a long random topic, saves it to Credential Manager, and prints it once so you can
subscribe in the ntfy iPhone app. Treat the topic like a password. With the channel on
**Auto**, ntfy is used only when Telegram isn't set up or fails. **Both** sends every push to
both.

## Tests

```powershell
cd core
uv run python -m pytest -q
cd ..\hud
npm run build
```

The core tests cover the clap detector (double clap, applause, speech rejection, cancel), speech endpointing, sentence chunking, provider fallback (429, mid-stream failure), the tool-call loop, the
cache, commands, weather parsing, the WebSocket round trip and the origin check, free-slot
finding, the email digest rules, mail and booking phrases, and that a meeting is booked only
after the user's confirm (against a fake Google). Phase 5 adds: Telegram first with ntfy as
backup, push categories, no email text in pushes, the brief with an expired Google sign-in, the
once-a-day location lookup, the summary (model recap, rules fallback, no sender names sent to
the model), and the daily clock's grace windows. Tests can never reach a real phone.

## Privacy and safety

- The core binds to `127.0.0.1` only and refuses WebSocket connections from any origin except
  the HUD.
- Settings, history, the task log and daily summaries live in `Documents\Jarvis`
  (`JARVIS_DATA_DIR` overrides this).
- Secrets live in Windows Credential Manager via `keyring`.
- Google access is least-privilege: mail is read-only, and Jarvis can't send, delete or label
  anything. The OAuth client and refresh token sit in Credential Manager, never in files.
- Email stays on the laptop: mail requests are handled locally, never by Gemini. With Ollama
  running, the local model writes the summaries; without it, simple rules group the mail. Email
  text is never stored in the chat history the cloud brain sees. You can opt in to Gemini
  summaries in Settings.
- Pushes are one-line status notes: counts, your own meetings, the weather. Never email
  senders, subjects or text. The Telegram token, chat id and ntfy topic sit in Credential
  Manager, and request logging is off so the token never reaches a log.
- The day-summary recap is written by the brain from counts and your bookings only. The full
  log (including who an email you read was from) stays in the local file.
- Location: coordinates go to OpenStreetMap rounded to about 1 km, at most once a day.
- Booking needs you: the cloud model has no tool that books. It can only propose slots. "confirm"
  is matched on the laptop from your own words or click, and books exactly once.
