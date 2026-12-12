"""Thin async client for the Gmail, Calendar and People REST APIs.

Plain httpx so tests can plug in a fake Google with httpx.MockTransport.
`token_provider` is a blocking callable returning an access token.
"""

from __future__ import annotations

import asyncio
import base64
import re
from datetime import datetime
from email.utils import parseaddr
from typing import Any, Callable

import httpx

from .auth import NeedsGoogleAuth

GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
CAL = "https://www.googleapis.com/calendar/v3"
PEOPLE = "https://people.googleapis.com/v1"


class GoogleAPI:
    def __init__(self, token_provider: Callable[[], str], transport: httpx.AsyncBaseTransport | None = None):
        self.token_provider = token_provider
        self.transport = transport

    async def _request(self, method: str, url: str, **kw) -> dict[str, Any]:
        token = await asyncio.to_thread(self.token_provider)
        async with httpx.AsyncClient(transport=self.transport, timeout=20) as client:
            r = await client.request(method, url, headers={"Authorization": f"Bearer {token}"}, **kw)
        if r.status_code == 401:
            raise NeedsGoogleAuth("Google rejected the sign-in; please sign in again.")
        r.raise_for_status()
        return r.json() if r.content else {}

    # ---- Gmail (read-only) ---------------------------------------------------
    async def unread_since(self, since: datetime, limit: int = 30) -> list[dict[str, Any]]:
        q = f"is:unread after:{int(since.timestamp())} -in:chats"
        data = await self._request("GET", f"{GMAIL}/messages", params={"q": q, "maxResults": limit})
        ids = [m["id"] for m in data.get("messages", [])]
        return list(await asyncio.gather(*(self.message_meta(i) for i in ids)))

    async def unread_count(self) -> int:
        """Unread messages in the inbox: one cheap call, no message content."""
        data = await self._request("GET", f"{GMAIL}/labels/INBOX")
        return int(data.get("messagesUnread", 0))

    async def message_meta(self, msg_id: str) -> dict[str, Any]:
        params = [("format", "metadata")] + [
            ("metadataHeaders", h) for h in ("From", "To", "Subject", "Date", "List-Unsubscribe")
        ]
        m = await self._request("GET", f"{GMAIL}/messages/{msg_id}", params=params)
        headers = {h["name"].lower(): h["value"] for h in m.get("payload", {}).get("headers", [])}
        name, addr = parseaddr(headers.get("from", ""))
        return {
            "id": m["id"],
            "thread_id": m.get("threadId"),
            "from_name": name or addr.split("@")[0],
            "from_email": addr.lower(),
            "to": headers.get("to", ""),
            "subject": headers.get("subject", "(no subject)"),
            "date": headers.get("date", ""),
            "snippet": _unescape(m.get("snippet", "")),
            "labels": m.get("labelIds", []),
            "unsubscribe": "list-unsubscribe" in headers,
        }

    async def latest_from(self, who: str) -> dict[str, Any] | None:
        """Newest message whose sender matches `who` (a name or address)."""
        data = await self._request("GET", f"{GMAIL}/messages", params={"q": f"from:({who})", "maxResults": 1})
        msgs = data.get("messages", [])
        if not msgs:
            return None
        meta = await self.message_meta(msgs[0]["id"])
        thread = await self._request("GET", f"{GMAIL}/threads/{meta['thread_id']}", params={"format": "full"})
        bodies = []
        for msg in thread.get("messages", []):
            hdrs = {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}
            bodies.append({"from": hdrs.get("from", ""), "date": hdrs.get("date", ""),
                           "text": _plain_text(msg.get("payload", {}))[:4000]})
        meta["thread"] = bodies
        return meta

    async def last_with(self, email: str) -> dict[str, Any] | None:
        """Newest message from or to `email`: headers and Gmail's snippet only."""
        data = await self._request("GET", f"{GMAIL}/messages", params={
            "q": f"(from:{email} OR to:{email}) -in:chats", "maxResults": 1,
        })
        msgs = data.get("messages", [])
        return await self.message_meta(msgs[0]["id"]) if msgs else None

    # ---- People (read-only) --------------------------------------------------
    async def find_email(self, name: str) -> list[dict[str, str]]:
        """Look a person up in contacts, then 'other contacts', then recent mail senders."""
        found: list[dict[str, str]] = []
        for url, mask in ((f"{PEOPLE}/people:searchContacts", "names,emailAddresses"),
                          (f"{PEOPLE}/otherContacts:search", "names,emailAddresses")):
            try:
                await self._request("GET", url, params={"query": "", "readMask": mask})  # warm-up, per API docs
                data = await self._request("GET", url, params={"query": name, "readMask": mask, "pageSize": 5})
            except httpx.HTTPStatusError:
                continue
            for r in data.get("results", []):
                p = r.get("person", {})
                display = (p.get("names") or [{}])[0].get("displayName", name)
                for e in p.get("emailAddresses", []):
                    found.append({"name": display, "email": e["value"].lower()})
            if found:
                return _dedupe(found)
        data = await self._request("GET", f"{GMAIL}/messages", params={"q": f"from:({name})", "maxResults": 5})
        for m in data.get("messages", []):
            meta = await self.message_meta(m["id"])
            if meta["from_email"]:
                found.append({"name": meta["from_name"], "email": meta["from_email"]})
        return _dedupe(found)

    # ---- Calendar ------------------------------------------------------------
    async def events(self, start: datetime, end: datetime, tz: str) -> list[dict[str, Any]]:
        data = await self._request("GET", f"{CAL}/calendars/primary/events", params={
            "timeMin": start.isoformat(), "timeMax": end.isoformat(), "timeZone": tz,
            "singleEvents": "true", "orderBy": "startTime", "maxResults": 25,
        })
        out = []
        for e in data.get("items", []):
            if e.get("status") == "cancelled":
                continue
            s, en = e.get("start", {}), e.get("end", {})
            link = e.get("hangoutLink") or next(
                (p.get("uri") for p in e.get("conferenceData", {}).get("entryPoints", []) if p.get("entryPointType") == "video"),
                None,
            ) or _find_link(e.get("location", "") + " " + e.get("description", ""))
            out.append({
                "id": e.get("id"),
                "attendees": [
                    {"name": a.get("displayName") or a.get("email", "").split("@")[0], "email": a.get("email", "").lower(),
                     "self": bool(a.get("self")), "response": a.get("responseStatus")}
                    for a in e.get("attendees", [])
                    if not a.get("resource") and a.get("email")
                ],
                "title": e.get("summary", "(no title)"),
                "start": s.get("dateTime") or s.get("date"),
                "end": en.get("dateTime") or en.get("date"),
                "all_day": "date" in s,
                "link": link,
                "location": e.get("location"),
            })
        return out

    async def freebusy(self, emails: list[str], start: datetime, end: datetime, tz: str) -> dict[str, Any]:
        body = {"timeMin": start.isoformat(), "timeMax": end.isoformat(), "timeZone": tz,
                "items": [{"id": "primary"}] + [{"id": e} for e in emails]}
        data = await self._request("POST", f"{CAL}/freeBusy", json=body)
        return data.get("calendars", {})

    async def create_event(self, title: str, start: datetime, end: datetime, tz: str,
                           attendees: list[str], description: str = "") -> dict[str, Any]:
        body = {
            "summary": title,
            "description": description,
            "start": {"dateTime": start.isoformat(), "timeZone": tz},
            "end": {"dateTime": end.isoformat(), "timeZone": tz},
            "attendees": [{"email": a} for a in attendees],
            "conferenceData": {"createRequest": {"requestId": f"jarvis-{int(start.timestamp())}",
                                                 "conferenceSolutionKey": {"type": "hangoutsMeet"}}},
        }
        return await self._request(
            "POST", f"{CAL}/calendars/primary/events",
            params={"conferenceDataVersion": 1, "sendUpdates": "all"}, json=body,
        )


def _dedupe(items: list[dict[str, str]]) -> list[dict[str, str]]:
    seen, out = set(), []
    for i in items:
        if i["email"] not in seen:
            seen.add(i["email"])
            out.append(i)
    return out


def _find_link(text: str) -> str | None:
    m = re.search(r"https://(?:meet\.google\.com|[\w.-]*zoom\.us|teams\.microsoft\.com)/\S+", text or "")
    return m.group(0).rstrip(").,>") if m else None


def _unescape(s: str) -> str:
    import html

    return html.unescape(s)


def _plain_text(payload: dict[str, Any]) -> str:
    """Best-effort text body of a Gmail message payload."""
    mime = payload.get("mimeType", "")
    data = payload.get("body", {}).get("data")
    if mime == "text/plain" and data:
        return _b64(data)
    texts = [_plain_text(p) for p in payload.get("parts", [])]
    text = "\n".join(t for t in texts if t)
    if text:
        return text
    if mime == "text/html" and data:
        return re.sub(r"<[^>]+>", " ", _b64(data))
    return ""


def _b64(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
