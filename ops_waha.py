#!/usr/bin/env python3
"""High-level WAHA OSINT operations (dossier, dumps, presence).

Author: Hackerpunk — PhD Curzi Fernando Lucio (hackerpunk.it)
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

import phone_osint
from presence_monitor import PresenceMonitor, PresenceStore, ascii_heatmap, compute_metrics
from waha_client import WahaClient, WahaError, require_waha


def download_url(url: str, dest: Path, timeout: int = 30) -> bool:
    try:
        resp = requests.get(url, timeout=timeout)
        if resp.status_code != 200 or not resp.content:
            return False
        dest.write_bytes(resp.content)
        return True
    except requests.RequestException:
        return False


def waha_health(client: WahaClient | None = None) -> dict[str, Any]:
    client = client or require_waha()
    report: dict[str, Any] = {
        "ok": True,
        "queried_at": datetime.now(timezone.utc).isoformat(),
        "base_url": client.cfg.base_url,
        "session": client.cfg.session,
    }
    try:
        report["server"] = client.server_status()
    except WahaError as e:
        report["server_error"] = str(e)
        report["ok"] = False
    try:
        report["session_info"] = client.get_session()
    except WahaError as e:
        report["session_error"] = str(e)
        report["ok"] = False
    try:
        report["me"] = client.me()
    except WahaError as e:
        report["me_error"] = str(e)
    return report


def build_dossier(
    phone: str,
    out_dir: Path,
    *,
    rapidapi_key: str | None = None,
    enrich_rapidapi: bool = True,
) -> dict[str, Any]:
    client = require_waha()
    phone = phone_osint.sanitize_phone(phone)
    chat_id = client.to_chat_id(phone)
    dossier: dict[str, Any] = {
        "ok": True,
        "queried_at": datetime.now(timezone.utc).isoformat(),
        "phone": phone,
        "chat_id": chat_id,
        "source": "waha+rapidapi" if rapidapi_key and enrich_rapidapi else "waha",
        "waha": {},
        "rapidapi": {},
    }

    # exists
    try:
        dossier["waha"]["check_exists"] = client.check_exists(phone)
    except WahaError as e:
        dossier["waha"]["check_exists_error"] = str(e)
        dossier["ok"] = False

    # contact
    try:
        dossier["waha"]["contact"] = client.get_contact(chat_id)
    except WahaError as e:
        dossier["waha"]["contact_error"] = str(e)

    # about
    try:
        dossier["waha"]["about"] = client.get_about(chat_id)
    except WahaError as e:
        dossier["waha"]["about_error"] = str(e)

    # picture
    try:
        pic = client.get_profile_picture(chat_id)
        dossier["waha"]["profile_picture"] = pic
        url = None
        if isinstance(pic, dict):
            url = pic.get("profilePictureURL") or pic.get("url")
        if url:
            dest = out_dir / f"waha_{phone}.jpg"
            if download_url(str(url), dest):
                dossier["waha"]["image_path"] = str(dest)
    except WahaError as e:
        dossier["waha"]["profile_picture_error"] = str(e)

    # presence snapshot
    try:
        client.presence_subscribe(chat_id)
        dossier["waha"]["presence"] = client.presence_get(chat_id)
    except WahaError as e:
        dossier["waha"]["presence_error"] = str(e)

    # LID resolve if returned
    exists = dossier["waha"].get("check_exists") or {}
    if isinstance(exists, dict):
        lid = exists.get("chatId")
        if isinstance(lid, str) and lid.endswith("@lid"):
            try:
                dossier["waha"]["lid_resolve"] = client.resolve_lid(lid)
            except WahaError as e:
                dossier["waha"]["lid_resolve_error"] = str(e)

    if enrich_rapidapi and rapidapi_key:
        dossier["rapidapi"] = phone_osint.run_all(phone, rapidapi_key, out_dir, quiet=True)

    path = out_dir / f"dossier_{phone}_{int(time.time())}.json"
    phone_osint.write_json_report(path, dossier)
    dossier["report_path"] = str(path)
    return dossier


def dump_groups(out_dir: Path, limit: int = 100) -> dict[str, Any]:
    client = require_waha()
    data = client.list_groups(limit=limit, exclude_participants=False)
    report = {
        "ok": True,
        "queried_at": datetime.now(timezone.utc).isoformat(),
        "count": len(data) if isinstance(data, list) else None,
        "groups": data,
    }
    try:
        report["groups_count_api"] = client.groups_count()
    except WahaError:
        pass
    path = out_dir / f"waha_groups_{int(time.time())}.json"
    phone_osint.write_json_report(path, report)
    report["report_path"] = str(path)
    return report


def dump_chats(out_dir: Path, limit: int = 50) -> dict[str, Any]:
    client = require_waha()
    data = client.chats_overview(limit=limit)
    report = {
        "ok": True,
        "queried_at": datetime.now(timezone.utc).isoformat(),
        "count": len(data) if isinstance(data, list) else None,
        "chats": data,
    }
    path = out_dir / f"waha_chats_{int(time.time())}.json"
    phone_osint.write_json_report(path, report)
    report["report_path"] = str(path)
    return report


def dump_contacts(out_dir: Path, limit: int = 500) -> dict[str, Any]:
    client = require_waha()
    data = client.get_all_contacts(limit=limit)
    report = {
        "ok": True,
        "queried_at": datetime.now(timezone.utc).isoformat(),
        "count": len(data) if isinstance(data, list) else None,
        "contacts": data,
    }
    path = out_dir / f"waha_contacts_{int(time.time())}.json"
    phone_osint.write_json_report(path, report)
    report["report_path"] = str(path)
    return report


def dump_channels(out_dir: Path, search: bool = False) -> dict[str, Any]:
    client = require_waha()
    report: dict[str, Any] = {
        "ok": True,
        "queried_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        report["channels"] = client.list_channels()
    except WahaError as e:
        report["channels_error"] = str(e)
        report["ok"] = False
    if search:
        try:
            report["search_recommended"] = client.search_channels_by_view("RECOMMENDED")
        except WahaError as e:
            report["search_error"] = str(e)
    path = out_dir / f"waha_channels_{int(time.time())}.json"
    phone_osint.write_json_report(path, report)
    report["report_path"] = str(path)
    return report


def dump_messages(chat_id: str, out_dir: Path, limit: int = 50) -> dict[str, Any]:
    client = require_waha()
    cid = client.to_chat_id(chat_id)
    data = client.chat_messages(cid, limit=limit)
    report = {
        "ok": True,
        "queried_at": datetime.now(timezone.utc).isoformat(),
        "chat_id": cid,
        "count": len(data) if isinstance(data, list) else None,
        "messages": data,
    }
    safe = cid.replace("@", "_at_")
    path = out_dir / f"waha_messages_{safe}_{int(time.time())}.json"
    phone_osint.write_json_report(path, report)
    report["report_path"] = str(path)
    return report


def run_presence_monitor(
    targets: list[str],
    out_dir: Path,
    *,
    duration_sec: float = 300,
    interval: float = 15,
    on_events=None,
) -> dict[str, Any]:
    client = require_waha()
    stamp = int(time.time())
    store_path = out_dir / "presence" / f"presence_{stamp}.jsonl"
    store = PresenceStore(store_path)
    monitor = PresenceMonitor(
        client,
        targets,
        store,
        interval=interval,
        resubscribe_every=300,
        keep_online=True,
    )
    result = monitor.run(duration_sec, on_events=on_events)
    metrics_path = out_dir / "presence" / f"metrics_{stamp}.json"
    phone_osint.write_json_report(metrics_path, result["metrics"])
    result["metrics_path"] = str(metrics_path)
    # attach heatmaps text
    heatmaps = {}
    for target, data in (result["metrics"].get("targets") or {}).items():
        heatmaps[target] = ascii_heatmap(data.get("hourly_online_minutes") or [])
    result["heatmaps"] = heatmaps
    summary_path = out_dir / "presence" / f"presence_report_{stamp}.json"
    phone_osint.write_json_report(summary_path, result)
    result["report_path"] = str(summary_path)
    return result


def presence_report_from_file(jsonl_path: Path) -> dict[str, Any]:
    store = PresenceStore(jsonl_path)
    rows = store.load()
    metrics = compute_metrics(rows)
    return {
        "ok": True,
        "store": str(jsonl_path),
        "events": len(rows),
        "metrics": metrics,
        "heatmaps": {
            t: ascii_heatmap(d.get("hourly_online_minutes") or [])
            for t, d in (metrics.get("targets") or {}).items()
        },
    }


def group_preview_waha(code_or_url: str, out_dir: Path) -> dict[str, Any]:
    client = require_waha()
    raw = client.group_join_info(code_or_url)
    report = {
        "ok": True,
        "queried_at": datetime.now(timezone.utc).isoformat(),
        "input": code_or_url,
        "provider": "waha",
        "raw": raw,
    }
    path = out_dir / f"group_waha_{int(time.time())}.json"
    phone_osint.write_json_report(path, report)
    report["report_path"] = str(path)
    return report
