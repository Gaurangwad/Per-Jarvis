"""Google sign-in for Gmail (read-only), Calendar and Contacts (read-only).

Least privilege: Jarvis can read mail but never send or delete it, read and
create calendar events, check free/busy, and look up contacts.

The OAuth client (a "Desktop app" client from your Google Cloud project in
Testing mode) and the refresh token live in Windows Credential Manager as
separate short secrets: Credential Manager rejects long values.

Testing-mode refresh tokens expire after 7 days; when that happens calls raise
NeedsGoogleAuth and the HUD offers a one-click sign-in.

CLI:
    uv run python -m jarvis.google.auth setup C:\\path\\to\\client_secret.json
    uv run python -m jarvis.google.auth status
    uv run python -m jarvis.google.auth signout
"""

from __future__ import annotations

import json
import logging
import sys
import threading
from pathlib import Path

from ..secrets import delete_secret, get_secret, set_secret

log = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.freebusy",
    "https://www.googleapis.com/auth/contacts.readonly",
    "https://www.googleapis.com/auth/contacts.other.readonly",
]
TOKEN_URI = "https://oauth2.googleapis.com/token"
K_ID, K_SECRET, K_REFRESH = "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN"


class NeedsGoogleAuth(RuntimeError):
    """No Google sign-in yet, or it expired (Testing mode: every 7 days)."""


class GoogleAuth:
    def __init__(self) -> None:
        self._creds = None
        self._lock = threading.Lock()

    @staticmethod
    def has_client() -> bool:
        return bool(get_secret(K_ID) and get_secret(K_SECRET))

    @staticmethod
    def signed_in() -> bool:
        return bool(get_secret(K_REFRESH))

    def access_token(self) -> str:
        """A valid access token, refreshing if needed. Blocking: call from a thread."""
        from google.auth.exceptions import RefreshError
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        with self._lock:
            refresh = get_secret(K_REFRESH)
            if not (refresh and self.has_client()):
                raise NeedsGoogleAuth("Google isn't connected yet.")
            if self._creds is None or self._creds.refresh_token != refresh:
                self._creds = Credentials(
                    token=None, refresh_token=refresh, token_uri=TOKEN_URI,
                    client_id=get_secret(K_ID), client_secret=get_secret(K_SECRET), scopes=SCOPES,
                )
            if not self._creds.valid:
                try:
                    self._creds.refresh(Request())
                except RefreshError as exc:
                    self._creds = None
                    raise NeedsGoogleAuth("Google sign-in expired; please sign in again.") from exc
            return self._creds.token

    def sign_in(self) -> None:
        """Run the browser consent flow on this laptop. Blocking."""
        from google_auth_oauthlib.flow import InstalledAppFlow

        if not self.has_client():
            raise NeedsGoogleAuth(
                "No Google OAuth client saved. Run: uv run python -m jarvis.google.auth setup client_secret.json"
            )
        config = {"installed": {
            "client_id": get_secret(K_ID), "client_secret": get_secret(K_SECRET),
            "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": TOKEN_URI,
            "redirect_uris": ["http://localhost"],
        }}
        flow = InstalledAppFlow.from_client_config(config, SCOPES)
        creds = flow.run_local_server(
            host="localhost", port=0, open_browser=True, prompt="consent", access_type="offline",
            authorization_prompt_message="If no browser tab opened, open this link to sign in:\n{url}\n",
            success_message="Jarvis is connected to Google. You can close this tab.",
        )
        if not creds.refresh_token:
            raise RuntimeError("Google didn't return a refresh token; try signing in again.")
        set_secret(K_REFRESH, creds.refresh_token)
        with self._lock:
            self._creds = creds
        log.info("google sign-in complete")


def save_client(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    client = data.get("installed") or data.get("web")
    if not client or "client_id" not in client:
        raise ValueError("That isn't an OAuth client file (expected an 'installed' Desktop app client).")
    if "installed" not in data:
        print("Note: this is a Web client; a Desktop app client is recommended.")
    set_secret(K_ID, client["client_id"])
    set_secret(K_SECRET, client["client_secret"])


def _main(argv: list[str]) -> int:
    if not argv or argv[0] not in {"setup", "signin", "status", "signout"}:
        print(__doc__)
        return 1
    auth = GoogleAuth()
    if argv[0] == "setup":
        if len(argv) < 2:
            print("Give the path to the client_secret JSON you downloaded from Google Cloud.")
            return 1
        path = Path(argv[1].strip('"'))
        if not path.is_file():
            print(f"File not found: {path}\nUse the real name of the JSON you downloaded (it starts with client_secret_).")
            return 1
        save_client(path)
        print("OAuth client saved to Windows Credential Manager. You can delete the JSON file now.")
        auth.sign_in()
        print("Signed in.")
    elif argv[0] == "signin":
        auth.sign_in()
        print("Signed in.")
    elif argv[0] == "status":
        print(f"client: {'saved' if auth.has_client() else 'missing'}; sign-in: {'yes' if auth.signed_in() else 'no'}")
        if auth.signed_in():
            try:
                auth.access_token()
                print("token: valid")
            except NeedsGoogleAuth as exc:
                print(f"token: {exc}")
    elif argv[0] == "signout":
        delete_secret(K_REFRESH)
        print("Signed out (refresh token removed).")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
