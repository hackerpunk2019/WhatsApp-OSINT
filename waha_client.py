#!/usr/bin/env python3
"""WAHA HTTP client — OSINT-focused wrappers around the WhatsApp HTTP API.

Author: Hackerpunk — PhD Curzi Fernando Lucio (hackerpunk.it)
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import requests


class WahaError(Exception):
    def __init__(self, message: str, status: int | None = None, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body


@dataclass
class WahaConfig:
    base_url: str
    session: str = "default"
    api_key: str = ""
    timeout: int = 60

    @classmethod
    def from_env(cls) -> "WahaConfig | None":
        base = (os.getenv("WAHA_URL") or "").rstrip("/")
        if not base:
            return None
        return cls(
            base_url=base,
            session=os.getenv("WAHA_SESSION") or "default",
            api_key=os.getenv("WAHA_API_KEY") or "",
            timeout=int(os.getenv("WAHA_TIMEOUT") or "60"),
        )


class WahaClient:
    def __init__(self, cfg: WahaConfig):
        self.cfg = cfg
        self.session_http = requests.Session()
        if cfg.api_key:
            self.session_http.headers["X-Api-Key"] = cfg.api_key
        self.session_http.headers["Accept"] = "application/json"

    # ── low-level ────────────────────────────────────────────────────────────

    def _url(self, path: str) -> str:
        if not path.startswith("/"):
            path = "/" + path
        return f"{self.cfg.base_url}{path}"

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        kwargs.setdefault("timeout", self.cfg.timeout)
        try:
            resp = self.session_http.request(method, self._url(path), **kwargs)
        except requests.RequestException as e:
            raise WahaError(f"WAHA network error: {e}") from e

        body = (resp.text or "").strip()
        if resp.status_code >= 400:
            raise WahaError(
                f"WAHA HTTP {resp.status_code}: {body[:300] or resp.reason}",
                resp.status_code,
                body,
            )
        if not body:
            return None
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "application/json" in ctype or body[:1] in "{[":
            try:
                return resp.json()
            except ValueError:
                return {"raw": body}
        return {"raw": body}

    def get(self, path: str, **kwargs: Any) -> Any:
        return self._request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> Any:
        return self._request("POST", path, **kwargs)

    @staticmethod
    def enc(chat_id: str) -> str:
        return quote(chat_id, safe="")

    @staticmethod
    def to_chat_id(phone_or_id: str) -> str:
        value = phone_or_id.strip()
        if "@" in value:
            return value
        digits = "".join(ch for ch in value if ch.isdigit())
        return f"{digits}@c.us"

    # ── server / session ─────────────────────────────────────────────────────

    def server_status(self) -> Any:
        return self.get("/api/server/status")

    def list_sessions(self, all_sessions: bool = True) -> Any:
        return self.get("/api/sessions/", params={"all": str(all_sessions).lower()})

    def get_session(self, name: str | None = None) -> Any:
        sess = name or self.cfg.session
        return self.get(f"/api/sessions/{self.enc(sess)}")

    def me(self) -> Any:
        return self.get(f"/api/sessions/{self.enc(self.cfg.session)}/me")

    def start_session(self, name: str | None = None) -> Any:
        sess = name or self.cfg.session
        return self.post(f"/api/sessions/{self.enc(sess)}/start")

    def get_qr(self) -> Any:
        """Return QR payload if session needs auth (engine-dependent)."""
        return self.get(f"/api/{self.enc(self.cfg.session)}/auth/qr", params={"format": "raw"})

    # ── contacts / phone intel ───────────────────────────────────────────────

    def check_exists(self, phone: str) -> Any:
        digits = "".join(ch for ch in phone if ch.isdigit())
        return self.get(
            "/api/contacts/check-exists",
            params={"phone": digits, "session": self.cfg.session},
        )

    def get_contact(self, contact_id: str) -> Any:
        return self.get(
            "/api/contacts",
            params={"contactId": contact_id, "session": self.cfg.session},
        )

    def get_all_contacts(self, limit: int | None = 500, offset: int = 0) -> Any:
        params: dict[str, Any] = {"session": self.cfg.session, "offset": offset}
        if limit is not None:
            params["limit"] = limit
        return self.get("/api/contacts/all", params=params)

    def get_about(self, contact_id: str) -> Any:
        return self.get(
            "/api/contacts/about",
            params={"contactId": contact_id, "session": self.cfg.session},
        )

    def get_profile_picture(self, contact_id: str, refresh: bool = False) -> Any:
        return self.get(
            "/api/contacts/profile-picture",
            params={
                "contactId": contact_id,
                "session": self.cfg.session,
                "refresh": str(refresh).lower(),
            },
        )

    def resolve_lid(self, lid: str) -> Any:
        return self.get(f"/api/{self.enc(self.cfg.session)}/lids/{self.enc(lid)}")

    # ── presence ─────────────────────────────────────────────────────────────

    def presence_subscribe(self, chat_id: str) -> Any:
        cid = self.to_chat_id(chat_id)
        return self.post(f"/api/{self.enc(self.cfg.session)}/presence/{self.enc(cid)}/subscribe")

    def presence_get(self, chat_id: str) -> Any:
        cid = self.to_chat_id(chat_id)
        return self.get(f"/api/{self.enc(self.cfg.session)}/presence/{self.enc(cid)}")

    def presence_all(self) -> Any:
        return self.get(f"/api/{self.enc(self.cfg.session)}/presence")

    def presence_set(self, presence: str, chat_id: str | None = None) -> Any:
        body: dict[str, Any] = {"presence": presence}
        if chat_id:
            body["chatId"] = self.to_chat_id(chat_id)
        return self.post(f"/api/{self.enc(self.cfg.session)}/presence", json=body)

    # ── groups ───────────────────────────────────────────────────────────────

    def group_join_info(self, code_or_url: str) -> Any:
        return self.get(
            f"/api/{self.enc(self.cfg.session)}/groups/join-info",
            params={"code": code_or_url},
        )

    def list_groups(
        self,
        limit: int | None = 100,
        offset: int = 0,
        exclude_participants: bool = False,
    ) -> Any:
        params: dict[str, Any] = {"offset": offset}
        if limit is not None:
            params["limit"] = limit
        if exclude_participants:
            params["exclude"] = "participants"
        return self.get(f"/api/{self.enc(self.cfg.session)}/groups", params=params)

    def get_group(self, group_id: str) -> Any:
        return self.get(f"/api/{self.enc(self.cfg.session)}/groups/{self.enc(group_id)}")

    def group_participants(self, group_id: str) -> Any:
        return self.get(
            f"/api/{self.enc(self.cfg.session)}/groups/{self.enc(group_id)}/participants"
        )

    def group_invite_code(self, group_id: str) -> Any:
        return self.get(
            f"/api/{self.enc(self.cfg.session)}/groups/{self.enc(group_id)}/invite-code"
        )

    def group_picture(self, group_id: str, refresh: bool = False) -> Any:
        return self.get(
            f"/api/{self.enc(self.cfg.session)}/groups/{self.enc(group_id)}/picture",
            params={"refresh": str(refresh).lower()},
        )

    def groups_count(self) -> Any:
        return self.get(f"/api/{self.enc(self.cfg.session)}/groups/count")

    # ── chats / messages ─────────────────────────────────────────────────────

    def list_chats(self, limit: int = 100, offset: int = 0) -> Any:
        return self.get(
            f"/api/{self.enc(self.cfg.session)}/chats",
            params={"limit": limit, "offset": offset, "sortBy": "messageTimestamp", "sortOrder": "desc"},
        )

    def chats_overview(self, limit: int = 50, offset: int = 0) -> Any:
        return self.get(
            f"/api/{self.enc(self.cfg.session)}/chats/overview",
            params={"limit": limit, "offset": offset},
        )

    def chat_picture(self, chat_id: str, refresh: bool = False) -> Any:
        return self.get(
            f"/api/{self.enc(self.cfg.session)}/chats/{self.enc(chat_id)}/picture",
            params={"refresh": str(refresh).lower()},
        )

    def chat_messages(self, chat_id: str, limit: int = 50, offset: int = 0) -> Any:
        return self.get(
            f"/api/{self.enc(self.cfg.session)}/chats/{self.enc(chat_id)}/messages",
            params={"limit": limit, "offset": offset},
        )

    # ── channels ─────────────────────────────────────────────────────────────

    def list_channels(self, role: str | None = None) -> Any:
        params: dict[str, Any] = {}
        if role:
            params["role"] = role
        return self.get(f"/api/{self.enc(self.cfg.session)}/channels", params=params or None)

    def get_channel(self, channel_id: str) -> Any:
        return self.get(f"/api/{self.enc(self.cfg.session)}/channels/{self.enc(channel_id)}")

    def search_channels_by_view(self, view: str = "RECOMMENDED", limit: int = 50) -> Any:
        return self.post(
            f"/api/{self.enc(self.cfg.session)}/channels/search/by-view",
            json={"view": view, "limit": limit, "startCursor": ""},
        )

    # ── status / screenshot helpers ──────────────────────────────────────────

    def get_statuses(self) -> Any:
        """Best-effort status/stories listing (engine-dependent)."""
        try:
            return self.get(f"/api/{self.enc(self.cfg.session)}/status")
        except WahaError:
            return self.get(f"/api/{self.enc(self.cfg.session)}/statuses")

    def screenshot(self) -> Any:
        return self.get(f"/api/screenshot", params={"session": self.cfg.session})


def require_waha() -> WahaClient:
    cfg = WahaConfig.from_env()
    if not cfg:
        raise WahaError(
            "WAHA non configurato. Imposta WAHA_URL (+ WAHA_SESSION / WAHA_API_KEY) in .env"
        )
    return WahaClient(cfg)
