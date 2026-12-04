#!/usr/bin/env python3
"""WhatsApp group invite OSINT — preview metadata via WAHA / HTTP providers.

Author: Hackerpunk — PhD Curzi Fernando Lucio (hackerpunk.it)
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import requests

INVITE_HOSTS = {"chat.whatsapp.com", "www.chat.whatsapp.com"}
INVITE_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{14,32}$")
JID_PHONE_RE = re.compile(r"^(\d{8,15})@(?:s\.whatsapp\.net|c\.us)$", re.I)


class GroupProviderError(Exception):
    def __init__(self, message: str, status: int | None = None, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body


@dataclass
class ProviderConfig:
    name: str
    base_url: str
    token: str = ""
    session: str = "default"
    timeout: int = 45


def parse_invite_input(raw: str) -> dict[str, str]:
    """Accept full invite URL or bare code → {code, url}."""
    value = (raw or "").strip()
    if not value:
        raise ValueError("Empty invite link/code")

    # Bare code
    if INVITE_CODE_RE.fullmatch(value):
        return {
            "code": value,
            "url": f"https://chat.whatsapp.com/{value}",
        }

    # Normalize accidental whitespace / tracking junk
    value = value.split()[0]
    if not value.startswith(("http://", "https://")):
        if value.startswith("chat.whatsapp.com/"):
            value = "https://" + value
        else:
            raise ValueError(f"Unrecognized invite input: {raw!r}")

    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    if host not in INVITE_HOSTS:
        raise ValueError(f"Not a chat.whatsapp.com invite URL: {raw!r}")

    path = unquote(parsed.path or "").strip("/")
    # path may be "CODE" or "invite/CODE" (rare)
    parts = [p for p in path.split("/") if p]
    if not parts:
        raise ValueError(f"Invite URL missing code: {raw!r}")
    code = parts[-1]
    if not INVITE_CODE_RE.fullmatch(code):
        raise ValueError(f"Invalid invite code in URL: {code!r}")

    return {
        "code": code,
        "url": f"https://chat.whatsapp.com/{code}",
    }


def jid_to_phone(jid: str | None) -> str | None:
    if not jid:
        return None
    m = JID_PHONE_RE.match(jid.strip())
    return m.group(1) if m else None


def extract_phones(preview: dict[str, Any]) -> list[str]:
    phones: list[str] = []
    seen: set[str] = set()

    def add(phone: str | None) -> None:
        if not phone or phone in seen:
            return
        seen.add(phone)
        phones.append(phone)

    add(jid_to_phone(preview.get("owner")))
    add(sanitize_digits(preview.get("owner_phone")))

    for p in preview.get("participants") or []:
        if not isinstance(p, dict):
            continue
        add(sanitize_digits(p.get("phone")))
        add(jid_to_phone(p.get("id") or p.get("jid")))

    return phones


def sanitize_digits(raw: Any) -> str | None:
    if raw is None:
        return None
    digits = re.sub(r"[^\d]", "", str(raw))
    if re.fullmatch(r"[1-9]\d{7,14}", digits):
        return digits
    return None


def detect_provider() -> ProviderConfig | None:
    explicit = (os.getenv("GROUP_PROVIDER") or "").strip().lower()
    candidates = [
        ("waha", _cfg_waha),
        ("whapi", _cfg_whapi),
        ("wasender", _cfg_wasender),
        ("wapito", _cfg_wapito),
        ("wapio", _cfg_wapio),
    ]
    if explicit:
        for name, factory in candidates:
            if name == explicit:
                cfg = factory()
                if not cfg:
                    raise GroupProviderError(
                        f"GROUP_PROVIDER={explicit} selected but required env vars are missing"
                    )
                return cfg
        raise GroupProviderError(
            f"Unknown GROUP_PROVIDER={explicit!r}. Use: waha, whapi, wasender, wapito, wapio"
        )

    for _, factory in candidates:
        cfg = factory()
        if cfg:
            return cfg
    return None


def _cfg_waha() -> ProviderConfig | None:
    base = (os.getenv("WAHA_URL") or "").rstrip("/")
    if not base:
        return None
    return ProviderConfig(
        name="waha",
        base_url=base,
        token=os.getenv("WAHA_API_KEY") or "",
        session=os.getenv("WAHA_SESSION") or "default",
    )


def _cfg_whapi() -> ProviderConfig | None:
    token = os.getenv("WHAPI_TOKEN") or os.getenv("WHAPI_API_KEY") or ""
    if not token:
        return None
    return ProviderConfig(
        name="whapi",
        base_url=(os.getenv("WHAPI_BASE_URL") or "https://gate.whapi.cloud").rstrip("/"),
        token=token,
    )


def _cfg_wasender() -> ProviderConfig | None:
    token = os.getenv("WASENDER_API_KEY") or os.getenv("WASENDER_TOKEN") or ""
    if not token:
        return None
    return ProviderConfig(
        name="wasender",
        base_url=(os.getenv("WASENDER_BASE_URL") or "https://www.wasenderapi.com").rstrip("/"),
        token=token,
    )


def _cfg_wapito() -> ProviderConfig | None:
    token = os.getenv("WAPITO_TOKEN") or os.getenv("WAPITO_API_KEY") or ""
    if not token:
        return None
    return ProviderConfig(
        name="wapito",
        base_url=(os.getenv("WAPITO_BASE_URL") or "https://api.wapito.com").rstrip("/"),
        token=token,
    )


def _cfg_wapio() -> ProviderConfig | None:
    token = os.getenv("WAPIO_TOKEN") or os.getenv("WAPIO_API_KEY") or ""
    if not token:
        return None
    return ProviderConfig(
        name="wapio",
        base_url=(os.getenv("WAPIO_BASE_URL") or "https://api.wapio.io").rstrip("/"),
        token=token,
    )


def _headers(cfg: ProviderConfig) -> dict[str, str]:
    headers = {"Accept": "application/json"}
    if not cfg.token:
        return headers
    if cfg.name == "waha":
        headers["X-Api-Key"] = cfg.token
    else:
        headers["Authorization"] = f"Bearer {cfg.token}"
    return headers


def _request(cfg: ProviderConfig, method: str, url: str, **kwargs: Any) -> Any:
    try:
        resp = requests.request(
            method,
            url,
            headers=_headers(cfg),
            timeout=cfg.timeout,
            **kwargs,
        )
    except requests.RequestException as e:
        raise GroupProviderError(f"{cfg.name} network error: {e}") from e

    body = (resp.text or "").strip()
    if resp.status_code == 404:
        raise GroupProviderError("Invite not found, expired, or revoked", 404, body)
    if resp.status_code == 401:
        raise GroupProviderError(f"{cfg.name} unauthorized — check API token/session", 401, body)
    if resp.status_code == 403:
        raise GroupProviderError(f"{cfg.name} forbidden — check plan/session permissions", 403, body)
    if resp.status_code == 429:
        raise GroupProviderError(f"{cfg.name} rate limited", 429, body)
    if resp.status_code >= 400:
        raise GroupProviderError(f"{cfg.name} HTTP {resp.status_code}", resp.status_code, body)

    if not body:
        return {}
    try:
        return resp.json()
    except ValueError:
        return {"raw": body}


def fetch_invite_preview(code: str, cfg: ProviderConfig) -> dict[str, Any]:
    if cfg.name == "waha":
        url = f"{cfg.base_url}/api/{cfg.session}/groups/join-info"
        raw = _request(cfg, "GET", url, params={"code": code})
    elif cfg.name == "whapi":
        raw = _request(cfg, "GET", f"{cfg.base_url}/groups/link/{code}")
    elif cfg.name == "wasender":
        raw = _request(cfg, "GET", f"{cfg.base_url}/api/groups/invite/{code}")
    elif cfg.name == "wapito":
        raw = _request(cfg, "GET", f"{cfg.base_url}/v1/groups/invite/{code}")
    elif cfg.name == "wapio":
        raw = _request(cfg, "GET", f"{cfg.base_url}/api/groups/invite/{code}")
    else:
        raise GroupProviderError(f"Unsupported provider: {cfg.name}")

    return normalize_preview(raw, provider=cfg.name, code=code)


def _unwrap(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {"raw": data}
    for key in ("data", "metadata", "group", "result"):
        nested = data.get(key)
        if isinstance(nested, dict):
            # Wapio: data.metadata
            if key == "data" and isinstance(nested.get("metadata"), dict):
                merged = dict(nested["metadata"])
                if nested.get("invite_code"):
                    merged.setdefault("invite_code", nested["invite_code"])
                return merged
            return nested
    return data


def normalize_preview(raw: Any, *, provider: str, code: str) -> dict[str, Any]:
    data = _unwrap(raw)
    participants_raw = (
        data.get("participants")
        or data.get("members")
        or data.get("users")
        or []
    )
    participants: list[dict[str, Any]] = []
    if isinstance(participants_raw, list):
        for item in participants_raw:
            if not isinstance(item, dict):
                continue
            jid = item.get("id") or item.get("jid") or item.get("lid")
            phone = sanitize_digits(item.get("phone")) or jid_to_phone(str(jid) if jid else None)
            role = item.get("role") or item.get("admin") or "member"
            if role is True:
                role = "admin"
            elif role in (False, None, ""):
                role = "member"
            participants.append(
                {
                    "id": jid,
                    "phone": phone,
                    "name": item.get("name") or item.get("notify") or item.get("pushName"),
                    "role": role,
                    "joined_at": item.get("joined_at") or item.get("joinedAt"),
                }
            )

    owner = data.get("owner") or data.get("creator") or data.get("ownerJid")
    size = (
        data.get("participants_count")
        or data.get("size")
        or data.get("participantsCount")
        or data.get("member_count")
    )
    if size is None and participants:
        size = len(participants)

    settings = data.get("settings") if isinstance(data.get("settings"), dict) else {}
    announce = data.get("is_announce")
    if announce is None:
        announce = data.get("announce") or settings.get("messages_admin_only")
    locked = data.get("is_locked")
    if locked is None:
        locked = data.get("restrict") or settings.get("info_admin_only")
    approval = data.get("membership_approval")
    if approval is None:
        approval = data.get("joinApprovalMode") or settings.get("membership_approval")

    picture = (
        data.get("picture")
        or data.get("pic")
        or data.get("icon")
        or data.get("imgUrl")
        or data.get("profilePicUrl")
    )

    created = data.get("created_at") or data.get("creation") or data.get("createdAt")
    if isinstance(created, (int, float)) and created > 10_000_000_000:
        # ms → s
        created = int(created) // 1000
    if isinstance(created, (int, float)):
        created_iso = datetime.fromtimestamp(int(created), tz=timezone.utc).isoformat()
    else:
        created_iso = created

    return {
        "ok": True,
        "provider": provider,
        "invite_code": data.get("invite_code") or code,
        "invite_url": f"https://chat.whatsapp.com/{data.get('invite_code') or code}",
        "id": data.get("id") or data.get("gid") or data.get("groupId"),
        "subject": data.get("subject") or data.get("name") or data.get("title"),
        "description": data.get("description") or data.get("desc") or data.get("about"),
        "owner": owner,
        "owner_phone": jid_to_phone(str(owner) if owner else None),
        "participants_count": size,
        "participants": participants,
        "picture": picture,
        "created_at": created_iso,
        "is_announce": bool(announce) if announce is not None else None,
        "is_locked": bool(locked) if locked is not None else None,
        "membership_approval": bool(approval) if approval is not None else None,
        "is_community_announce": data.get("is_community_announce") or data.get("isCommunityAnnounce"),
        "linked_parent": data.get("linkedParent") or data.get("linked_parent"),
        "settings": settings or None,
        "raw": raw,
    }


def download_group_picture(url: str, dest: Path, timeout: int = 30) -> bool:
    try:
        resp = requests.get(url, timeout=timeout)
        if resp.status_code != 200 or not resp.content:
            return False
        dest.write_bytes(resp.content)
        return True
    except requests.RequestException:
        return False


def load_links(link: str | None, links_file: Path | None) -> list[str]:
    items: list[str] = []
    if link:
        items.append(link.strip())
    if links_file:
        for line in links_file.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                items.append(line)
    # dedupe preserving order
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        if item not in seen:
            out.append(item)
            seen.add(item)
    return out


def provider_status() -> dict[str, Any]:
    cfg = None
    error = None
    try:
        cfg = detect_provider()
    except GroupProviderError as e:
        error = str(e)
    return {
        "configured": cfg is not None,
        "provider": cfg.name if cfg else None,
        "error": error,
        "env_hints": [
            "WAHA_URL + WAHA_SESSION (+ WAHA_API_KEY)",
            "WHAPI_TOKEN",
            "WASENDER_API_KEY",
            "WAPITO_TOKEN",
            "WAPIO_TOKEN",
            "optional GROUP_PROVIDER=waha|whapi|wasender|wapito|wapio",
        ],
    }
