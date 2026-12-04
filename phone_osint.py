#!/usr/bin/env python3
"""RapidAPI WhatsApp phone OSINT helpers.

Author: Hackerpunk — PhD Curzi Fernando Lucio (hackerpunk.it)
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

API_HOST = "whatsapp-osint.p.rapidapi.com"
API_BASE = f"https://{API_HOST}"

ENDPOINTS: dict[str, dict[str, str]] = {
    "1": {"key": "profile", "name": "Profile Photo", "url": "/wspic/b64", "method": "GET"},
    "2": {"key": "status", "name": "User Status", "url": "/about", "method": "GET"},
    "3": {"key": "business", "name": "Business Verification", "url": "/bizos", "method": "POST"},
    "4": {"key": "devices", "name": "Device Information", "url": "/devices", "method": "GET"},
    "5": {"key": "osint", "name": "Full OSINT Information", "url": "/wspic/dck", "method": "GET"},
    "6": {"key": "privacy", "name": "Privacy Settings", "url": "/privacy", "method": "GET"},
}

KEY_TO_CHOICE = {meta["key"]: choice for choice, meta in ENDPOINTS.items()}


class ApiError(Exception):
    def __init__(self, status: int, message: str, body: str = ""):
        super().__init__(message)
        self.status = status
        self.message = message
        self.body = body


def sanitize_phone(raw: str) -> str:
    return re.sub(r"[^\d]", "", raw)


def is_valid_phone(phone: str) -> bool:
    return bool(re.fullmatch(r"[1-9]\d{7,14}", phone))


def load_phones(phone: str | None, phones_file: Path | None) -> list[str]:
    phones: list[str] = []
    if phone:
        phones.append(sanitize_phone(phone))
    if phones_file:
        text = phones_file.read_text(encoding="utf-8")
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            phones.append(sanitize_phone(line))
    unique: list[str] = []
    seen: set[str] = set()
    for p in phones:
        if p and p not in seen:
            unique.append(p)
            seen.add(p)
    return unique


def load_rapidapi_key() -> str | None:
    api_key = os.getenv("RAPIDAPI_KEY")
    if not api_key or api_key.strip() in {"", "tu_api_key_aqui", "your_api_key_here"}:
        return None
    return api_key.strip()


def _headers(api_key: str, content_type: str | None = None) -> dict[str, str]:
    headers = {"x-rapidapi-key": api_key, "x-rapidapi-host": API_HOST}
    if content_type:
        headers["Content-Type"] = content_type
    return headers


def fetch_endpoint(
    phone: str,
    api_key: str,
    endpoint: str,
    method: str = "GET",
    *,
    max_retries: int = 3,
    timeout: int = 30,
) -> requests.Response:
    url = API_BASE + endpoint
    last_exc: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            if method.upper() == "GET":
                resp = requests.get(
                    url, headers=_headers(api_key), params={"phone": phone}, timeout=timeout
                )
            elif method.upper() == "POST":
                resp = requests.post(
                    url,
                    headers=_headers(api_key, "application/json"),
                    json={"phone": phone},
                    timeout=timeout,
                )
            else:
                raise ValueError(f"Unsupported method: {method}")
        except requests.RequestException as e:
            last_exc = e
            if attempt == max_retries:
                raise
            time.sleep(min(2**attempt, 8))
            continue
        if resp.status_code == 429 and attempt < max_retries:
            retry_after = resp.headers.get("Retry-After")
            wait = int(retry_after) if retry_after and retry_after.isdigit() else min(2**attempt, 15)
            time.sleep(wait)
            continue
        return resp
    assert last_exc is not None
    raise last_exc


def raise_for_api(resp: requests.Response) -> None:
    if resp.status_code == 200:
        return
    body = (resp.text or "").strip()
    if resp.status_code == 401:
        raise ApiError(401, "Invalid or missing RAPIDAPI_KEY", body)
    if resp.status_code == 403:
        raise ApiError(403, "Forbidden — check RapidAPI subscription/plan", body)
    if resp.status_code == 404:
        raise ApiError(404, "Not found (number unavailable or data hidden)", body)
    if resp.status_code == 429:
        raise ApiError(429, "Rate limit exceeded", body)
    raise ApiError(resp.status_code, f"HTTP {resp.status_code}", body)


def parse_json_or_text(resp: requests.Response) -> Any:
    ctype = (resp.headers.get("Content-Type") or "").lower()
    if "application/json" in ctype:
        try:
            return resp.json()
        except ValueError:
            return {"raw": resp.text}
    text = resp.text.strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except ValueError:
        return {"raw": text}


def save_b64_image(b64_str: str, path: Path) -> bool:
    try:
        if "," in b64_str and b64_str.lower().startswith("data:"):
            b64_str = b64_str.split(",", 1)[1]
        img = base64.b64decode(b64_str, validate=True)
        if not img:
            return False
        path.write_bytes(img)
        return True
    except Exception:
        return False


def write_json_report(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def process_profile_picture(
    phone: str, api_key: str, out_dir: Path, quiet: bool = False
) -> dict[str, Any]:
    result: dict[str, Any] = {"endpoint": "profile", "phone": phone, "ok": False}
    try:
        resp = fetch_endpoint(phone, api_key, "/wspic/b64", "GET")
        raise_for_api(resp)
    except (requests.RequestException, ApiError) as e:
        result["error"] = str(e)
        return result

    ctype = (resp.headers.get("Content-Type") or "").lower()
    body = resp.text.strip()
    fname = out_dir / f"whatsapp_{phone}.jpg"
    b64: str | None = None

    if "application/json" in ctype:
        data = parse_json_or_text(resp)
        result["raw"] = data
        if isinstance(data, dict):
            b64 = data.get("data") or data.get("image") or data.get("base64")
            if not b64 and isinstance(data.get("raw"), str):
                lo = data["raw"].lower()
                if "no profile picture" in lo:
                    result["ok"] = True
                    result["has_picture"] = False
                    return result
    else:
        lo = body.lower()
        if "no profile picture" in lo or "does not have a profile picture" in lo:
            result["ok"] = True
            result["has_picture"] = False
            return result
        b64 = body
        result["raw"] = {"base64_len": len(body)}

    if not b64:
        result["error"] = "No base64 field in response"
        return result
    if save_b64_image(b64, fname):
        result["ok"] = True
        result["has_picture"] = True
        result["image_path"] = str(fname)
    else:
        result["error"] = "Invalid base64 image payload"
    return result


def process_user_status(phone: str, api_key: str, quiet: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {"endpoint": "status", "phone": phone, "ok": False}
    try:
        resp = fetch_endpoint(phone, api_key, "/about", "GET")
        raise_for_api(resp)
        data = parse_json_or_text(resp)
    except (requests.RequestException, ApiError) as e:
        result["error"] = str(e)
        return result
    result["ok"] = True
    result["raw"] = data
    return result


def process_business_verification(
    phone: str, api_key: str, quiet: bool = False
) -> dict[str, Any]:
    result: dict[str, Any] = {"endpoint": "business", "phone": phone, "ok": False}
    try:
        resp = fetch_endpoint(phone, api_key, "/bizos", "POST")
        raise_for_api(resp)
        data = parse_json_or_text(resp)
    except (requests.RequestException, ApiError) as e:
        result["error"] = str(e)
        return result
    result["ok"] = True
    result["raw"] = data
    items = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
    if items and isinstance(items[0], dict):
        item = items[0]
        result["is_business"] = item.get("isBusiness", item.get("is_business"))
        result["verified_name"] = item.get("verifiedName") or item.get("business_name")
    return result


def process_device_info(phone: str, api_key: str, quiet: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {"endpoint": "devices", "phone": phone, "ok": False}
    try:
        resp = fetch_endpoint(phone, api_key, "/devices", "GET")
        raise_for_api(resp)
        data = parse_json_or_text(resp)
    except (requests.RequestException, ApiError) as e:
        result["error"] = str(e)
        return result
    result["ok"] = True
    result["raw"] = data
    return result


def process_osint_info(phone: str, api_key: str, quiet: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {"endpoint": "osint", "phone": phone, "ok": False}
    try:
        resp = fetch_endpoint(phone, api_key, "/wspic/dck", "GET")
        raise_for_api(resp)
        data = parse_json_or_text(resp)
    except (requests.RequestException, ApiError) as e:
        result["error"] = str(e)
        return result
    result["ok"] = True
    result["raw"] = data
    return result


def process_privacy_settings(phone: str, api_key: str, quiet: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {"endpoint": "privacy", "phone": phone, "ok": False}
    try:
        resp = fetch_endpoint(phone, api_key, "/privacy", "GET")
        raise_for_api(resp)
        data = parse_json_or_text(resp)
    except (requests.RequestException, ApiError) as e:
        result["error"] = str(e)
        return result
    result["ok"] = True
    result["raw"] = data
    return result


PROCESSORS = {
    "2": process_user_status,
    "3": process_business_verification,
    "4": process_device_info,
    "5": process_osint_info,
    "6": process_privacy_settings,
}


def run_query(
    choice: str, phone: str, api_key: str, out_dir: Path, quiet: bool = False
) -> dict[str, Any]:
    if choice == "1":
        return process_profile_picture(phone, api_key, out_dir, quiet=quiet)
    return PROCESSORS[choice](phone, api_key, quiet=quiet)  # type: ignore[operator]


def run_all(phone: str, api_key: str, out_dir: Path, quiet: bool = False) -> dict[str, Any]:
    bundle: dict[str, Any] = {
        "phone": phone,
        "queried_at": datetime.now(timezone.utc).isoformat(),
        "results": {},
    }
    for choice, meta in ENDPOINTS.items():
        bundle["results"][meta["key"]] = run_query(choice, phone, api_key, out_dir, quiet=quiet)
    return bundle
