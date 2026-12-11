"""API keys and tokens, stored in Windows Credential Manager via keyring.

Lookup order: keyring, then an environment variable of the same name (handy
for CI or a quick test). Nothing is ever written to the project folder.

CLI:
    uv run python -m jarvis.secrets set GEMINI_API_KEY
    uv run python -m jarvis.secrets list
    uv run python -m jarvis.secrets delete GROQ_API_KEY
"""

from __future__ import annotations

import getpass
import os
import sys

SERVICE = "jarvis-jr-pro-max"

KNOWN_KEYS = {
    "GEMINI_API_KEY": "Google AI Studio key (no billing linked)",
    "GROQ_API_KEY": "Groq free-plan key",
    "TELEGRAM_BOT_TOKEN": "Telegram bot token from BotFather",
    "TELEGRAM_CHAT_ID": "Your chat id with the bot",
    "NTFY_TOPIC": "Long random ntfy topic (backup push)",
}


def _keyring():
    try:
        import keyring

        return keyring
    except Exception:  # keyring missing or no backend
        return None


def get_secret(name: str) -> str | None:
    kr = _keyring()
    if kr is not None:
        try:
            value = kr.get_password(SERVICE, name)
            if value:
                return value
        except Exception:
            pass
    return os.environ.get(name) or None


def set_secret(name: str, value: str) -> None:
    kr = _keyring()
    if kr is None:
        raise RuntimeError("keyring is not available on this system")
    kr.set_password(SERVICE, name, value)


def delete_secret(name: str) -> None:
    kr = _keyring()
    if kr is not None:
        try:
            kr.delete_password(SERVICE, name)
        except Exception:
            pass


def _main(argv: list[str]) -> int:
    if len(argv) < 1 or argv[0] not in {"set", "list", "delete"}:
        print(__doc__)
        return 1
    cmd = argv[0]
    if cmd == "list":
        for key, desc in KNOWN_KEYS.items():
            state = "set" if get_secret(key) else "missing"
            print(f"{key:<20} {state:<8} {desc}")
        return 0
    if len(argv) < 2:
        print("Name the secret, e.g. GEMINI_API_KEY")
        return 1
    name = argv[1].upper()
    if cmd == "delete":
        delete_secret(name)
        print(f"Deleted {name}")
        return 0
    value = getpass.getpass(f"{name} (input hidden): ").strip()
    if not value:
        print("Nothing entered; unchanged.")
        return 1
    set_secret(name, value)
    print(f"Saved {name} to Windows Credential Manager.")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
