#!/usr/bin/env python3
"""Presence collector + daytime/evening/night usage metrics.

Author: Hackerpunk — PhD Curzi Fernando Lucio (hackerpunk.it)
"""

from __future__ import annotations

import json
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from waha_client import WahaClient, WahaError

BANDS = (
    ("notturna", range(0, 6)),
    ("diurna", range(6, 12)),
    ("pomeridiana", range(12, 18)),
    ("serale", range(18, 24)),
)

ACTIVE_STATES = {"online", "typing", "recording"}


def band_for_hour(hour: int) -> str:
    for name, hours in BANDS:
        if hour in hours:
            return name
    return "unknown"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class PresenceEvent:
    ts: float
    chat_id: str
    participant: str
    state: str
    last_seen: int | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ts": self.ts,
            "iso": datetime.fromtimestamp(self.ts, tz=timezone.utc).isoformat(),
            "chat_id": self.chat_id,
            "participant": self.participant,
            "state": self.state,
            "last_seen": self.last_seen,
        }


def parse_presence_payload(payload: Any, fallback_chat: str = "") -> list[PresenceEvent]:
    events: list[PresenceEvent] = []
    now = time.time()

    def handle_one(chat_id: str, presence_obj: dict[str, Any]) -> None:
        state = str(
            presence_obj.get("lastKnownPresence")
            or presence_obj.get("presence")
            or presence_obj.get("state")
            or "unknown"
        ).lower()
        last_seen = presence_obj.get("lastSeen")
        if isinstance(last_seen, str) and last_seen.isdigit():
            last_seen = int(last_seen)
        if not isinstance(last_seen, (int, float)):
            last_seen = None
        participant = str(
            presence_obj.get("participant")
            or presence_obj.get("id")
            or chat_id
        )
        events.append(
            PresenceEvent(
                ts=now,
                chat_id=chat_id or fallback_chat,
                participant=participant,
                state=state,
                last_seen=int(last_seen) if last_seen is not None else None,
            )
        )

    if payload is None:
        return events

    if isinstance(payload, dict):
        chat_id = str(payload.get("id") or payload.get("chatId") or fallback_chat)
        presences = payload.get("presences")
        if isinstance(presences, list):
            for p in presences:
                if isinstance(p, dict):
                    handle_one(chat_id, p)
        elif payload.get("lastKnownPresence") or payload.get("presence"):
            handle_one(chat_id, payload)
        return events

    if isinstance(payload, list):
        for item in payload:
            events.extend(parse_presence_payload(item, fallback_chat))
    return events


class PresenceStore:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, events: Iterable[PresenceEvent]) -> int:
        count = 0
        with self.path.open("a", encoding="utf-8") as fh:
            for ev in events:
                fh.write(json.dumps(ev.to_dict(), ensure_ascii=False) + "\n")
                count += 1
        return count

    def load(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        rows: list[dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return rows


def compute_metrics(rows: list[dict[str, Any]], sample_interval_hint: float = 15.0) -> dict[str, Any]:
    """Estimate online time from sampled presence states."""
    by_target: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        key = row.get("participant") or row.get("chat_id") or "unknown"
        by_target[str(key)].append(row)

    targets: dict[str, Any] = {}
    for target, events in by_target.items():
        events.sort(key=lambda r: float(r.get("ts") or 0))
        band_online_seconds = defaultdict(float)
        band_samples = defaultdict(int)
        state_counts: dict[str, int] = defaultdict(int)
        online_seconds = 0.0
        hour_online = [0.0] * 24
        transitions = 0
        prev_state = None
        sessions: list[dict[str, Any]] = []
        session_start: float | None = None

        for i, ev in enumerate(events):
            state = str(ev.get("state") or "unknown").lower()
            ts = float(ev.get("ts") or 0)
            dt = utc_now()
            try:
                dt = datetime.fromtimestamp(ts, tz=timezone.utc)
            except (OSError, ValueError, OverflowError):
                pass
            hour = dt.hour
            band = band_for_hour(hour)
            state_counts[state] += 1
            band_samples[band] += 1

            # duration attribution: from this sample to next (or hint)
            if i + 1 < len(events):
                duration = max(0.0, float(events[i + 1].get("ts") or ts) - ts)
                # clamp absurd gaps (offline overnight etc.)
                duration = min(duration, 30 * 60)
            else:
                duration = sample_interval_hint

            if state in ACTIVE_STATES:
                online_seconds += duration
                band_online_seconds[band] += duration
                hour_online[hour] += duration
                if session_start is None:
                    session_start = ts
            else:
                if session_start is not None:
                    sessions.append(
                        {
                            "start": datetime.fromtimestamp(session_start, tz=timezone.utc).isoformat(),
                            "end": datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(),
                            "duration_sec": round(ts - session_start, 1),
                        }
                    )
                    session_start = None

            if prev_state is not None and prev_state != state:
                transitions += 1
            prev_state = state

        if session_start is not None and events:
            last_ts = float(events[-1].get("ts") or session_start)
            sessions.append(
                {
                    "start": datetime.fromtimestamp(session_start, tz=timezone.utc).isoformat(),
                    "end": datetime.fromtimestamp(last_ts, tz=timezone.utc).isoformat(),
                    "duration_sec": round(last_ts - session_start, 1),
                }
            )

        total_span = 0.0
        if len(events) >= 2:
            total_span = max(0.0, float(events[-1]["ts"]) - float(events[0]["ts"]))

        dominant = max(band_online_seconds.items(), key=lambda kv: kv[1])[0] if band_online_seconds else None
        targets[target] = {
            "samples": len(events),
            "state_counts": dict(state_counts),
            "transitions": transitions,
            "online_seconds": round(online_seconds, 1),
            "online_minutes": round(online_seconds / 60.0, 2),
            "online_ratio": round(online_seconds / total_span, 4) if total_span > 0 else None,
            "observation_span_sec": round(total_span, 1),
            "bands": {
                name: {
                    "online_seconds": round(band_online_seconds.get(name, 0.0), 1),
                    "online_minutes": round(band_online_seconds.get(name, 0.0) / 60.0, 2),
                    "samples": band_samples.get(name, 0),
                }
                for name, _ in BANDS
            },
            "dominant_band": dominant,
            "hourly_online_minutes": [round(x / 60.0, 2) for x in hour_online],
            "sessions": sessions[-50:],  # keep last 50
            "session_count": len(sessions),
        }

    return {
        "generated_at": utc_now().isoformat(),
        "targets": targets,
        "bands_definition": {
            "notturna": "00-06",
            "diurna": "06-12",
            "pomeridiana": "12-18",
            "serale": "18-24",
        },
    }


def ascii_heatmap(hourly_minutes: list[float]) -> str:
    if not hourly_minutes:
        return ""
    peak = max(hourly_minutes) or 1.0
    blocks = " ▂▃▄▅▆▇█"
    chars = []
    for m in hourly_minutes:
        idx = int((m / peak) * (len(blocks) - 1))
        chars.append(blocks[idx])
    header = " ".join(f"{h:02d}" for h in range(0, 24, 3))
    return f"{''.join(chars)}\n{header} (UTC hours)"


class PresenceMonitor:
    def __init__(
        self,
        client: WahaClient,
        targets: list[str],
        store: PresenceStore,
        interval: float = 15.0,
        resubscribe_every: float = 300.0,
        keep_online: bool = True,
    ):
        self.client = client
        self.targets = [client.to_chat_id(t) for t in targets]
        self.store = store
        self.interval = interval
        self.resubscribe_every = resubscribe_every
        self.keep_online = keep_online

    def subscribe_all(self) -> None:
        for chat_id in self.targets:
            self.client.presence_subscribe(chat_id)
        if self.keep_online:
            try:
                self.client.presence_set("online")
            except WahaError:
                pass

    def poll_once(self) -> list[PresenceEvent]:
        collected: list[PresenceEvent] = []
        for chat_id in self.targets:
            try:
                payload = self.client.presence_get(chat_id)
                collected.extend(parse_presence_payload(payload, fallback_chat=chat_id))
            except WahaError as e:
                collected.append(
                    PresenceEvent(
                        ts=time.time(),
                        chat_id=chat_id,
                        participant=chat_id,
                        state=f"error:{e.status or 'net'}",
                        last_seen=None,
                    )
                )
        return collected

    def run(
        self,
        duration_sec: float,
        on_events=None,
    ) -> dict[str, Any]:
        self.subscribe_all()
        started = time.time()
        last_sub = started
        total_events = 0

        while True:
            now = time.time()
            if now - started >= duration_sec:
                break
            if now - last_sub >= self.resubscribe_every:
                self.subscribe_all()
                last_sub = now

            events = self.poll_once()
            written = self.store.append(events)
            total_events += written
            if on_events:
                on_events(events)

            elapsed = time.time() - started
            remaining = duration_sec - elapsed
            time.sleep(min(self.interval, max(0.5, remaining)))

        rows = self.store.load()
        metrics = compute_metrics(rows, sample_interval_hint=self.interval)
        return {
            "ok": True,
            "duration_sec": round(time.time() - started, 1),
            "events_written": total_events,
            "store": str(self.store.path),
            "metrics": metrics,
        }
