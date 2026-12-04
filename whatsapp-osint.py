#!/usr/bin/env python3
"""WhatsApp OSINT suite — RapidAPI phone intel + full WAHA recon.

Author: Hackerpunk — PhD Curzi Fernando Lucio (hackerpunk.it)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

import group_osint
import ops_waha
import phone_osint
import ui
from waha_client import WahaConfig, WahaError, require_waha

load_dotenv()

DEFAULT_OUTPUT_DIR = Path("output")


def ensure_out(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def backend_status() -> tuple[bool, bool, str]:
    rapid_ok = phone_osint.load_rapidapi_key() is not None
    cfg = WahaConfig.from_env()
    if not cfg:
        return False, rapid_ok, ""
    try:
        client = require_waha()
        info = client.get_session()
        status = ""
        if isinstance(info, dict):
            status = str(info.get("status") or info.get("engine") or "")
            name = info.get("name") or cfg.session
            status = f"session={name} status={status}"
        return True, rapid_ok, status
    except WahaError as e:
        return False, rapid_ok, str(e)


def print_phone_result(choice: str, result: dict[str, Any]) -> None:
    meta = phone_osint.ENDPOINTS[choice]
    if not result.get("ok"):
        ui.err(f"{meta['name']}: {result.get('error')}")
        return
    raw = result.get("raw")
    if choice == "1":
        if result.get("has_picture"):
            ui.ok(f"Foto salvata: {result.get('image_path')}")
        else:
            ui.warn("Nessuna foto profilo (assente o nascosta)")
        return
    if isinstance(raw, (dict, list)):
        ui.print_jsonish(meta["name"], raw)
    else:
        ui.ok(f"{meta['name']} OK")


# ── interactive flows ────────────────────────────────────────────────────────

def flow_phone_rapidapi(out_dir: Path) -> None:
    key = phone_osint.load_rapidapi_key()
    if not key:
        ui.err("RAPIDAPI_KEY mancante in .env")
        return
    ui.console.print("\n[bold]Phone RapidAPI[/bold]")
    for k, meta in phone_osint.ENDPOINTS.items():
        ui.console.print(f"  [yellow]{k}[/yellow] {meta['name']}")
    ui.console.print("  [yellow]a[/yellow] Tutti")
    choice = ui.ask("Scelta", "a").lower()
    phone = phone_osint.sanitize_phone(ui.ask("Numero (con prefisso, senza +)"))
    if not phone_osint.is_valid_phone(phone):
        ui.err("Numero non valido")
        return
    if choice == "a":
        bundle = phone_osint.run_all(phone, key, out_dir, quiet=True)
        path = out_dir / f"report_{phone}_{int(time.time())}.json"
        phone_osint.write_json_report(path, bundle)
        ui.print_jsonish("RapidAPI ALL", bundle, max_chars=6000)
        ui.ok(f"Report: {path}")
        return
    if choice not in phone_osint.ENDPOINTS:
        ui.err("Scelta non valida")
        return
    result = phone_osint.run_query(choice, phone, key, out_dir, quiet=True)
    print_phone_result(choice, result)
    path = out_dir / f"report_{phone}_{phone_osint.ENDPOINTS[choice]['key']}_{int(time.time())}.json"
    phone_osint.write_json_report(path, result)
    ui.ok(f"Report: {path}")


def flow_dossier(out_dir: Path) -> None:
    phone = phone_osint.sanitize_phone(ui.ask("Numero target (prefisso paese)"))
    if not phone_osint.is_valid_phone(phone):
        ui.err("Numero non valido")
        return
    enrich = ui.ask("Enrich anche via RapidAPI? [Y/n]", "Y").lower() not in {"n", "no"}
    key = phone_osint.load_rapidapi_key() if enrich else None
    with ui.console.status("[bold green]Building WAHA dossier..."):
        try:
            dossier = ops_waha.build_dossier(
                phone, out_dir, rapidapi_key=key, enrich_rapidapi=bool(key and enrich)
            )
        except WahaError as e:
            ui.err(str(e))
            return
    ui.kv_panel(
        f"Dossier {phone}",
        {
            "chat_id": dossier.get("chat_id"),
            "exists": (dossier.get("waha") or {}).get("check_exists"),
            "about": (dossier.get("waha") or {}).get("about"),
            "image": (dossier.get("waha") or {}).get("image_path"),
            "report": dossier.get("report_path"),
        },
    )
    if (dossier.get("waha") or {}).get("presence"):
        ui.print_jsonish("Presence snapshot", dossier["waha"]["presence"])
    ui.ok(f"Salvato: {dossier.get('report_path')}")


def flow_group_fallback(out_dir: Path) -> None:
    """Group invite via group_osint providers (includes WAHA URL adapter)."""
    raw = ui.ask("Invite URL o code")
    enrich = ui.ask("Enrich membri esposti via RapidAPI? [y/N]", "N").lower() in {"y", "yes"}
    key = phone_osint.load_rapidapi_key() if enrich else None

    report: dict[str, Any] = {
        "endpoint": "group",
        "ok": False,
        "input": raw,
    }
    try:
        parsed = group_osint.parse_invite_input(raw)
    except ValueError as e:
        ui.err(str(e))
        return
    report["invite_code"] = parsed["code"]
    report["invite_url"] = parsed["url"]

    try:
        cfg = group_osint.detect_provider()
    except group_osint.GroupProviderError as e:
        ui.err(str(e))
        return
    if not cfg:
        ui.err("Nessun group provider. Configura WAHA_URL o un token hosted.")
        return

    try:
        preview = group_osint.fetch_invite_preview(parsed["code"], cfg)
    except group_osint.GroupProviderError as e:
        ui.err(str(e))
        return

    report["ok"] = True
    report["preview"] = preview
    if preview.get("picture"):
        img = out_dir / f"group_{parsed['code']}.jpg"
        if group_osint.download_group_picture(str(preview["picture"]), img):
            report["image_path"] = str(img)
            ui.ok(f"Icona gruppo: {img}")

    ui.kv_panel(
        "Group preview",
        {
            "subject": preview.get("subject"),
            "id": preview.get("id"),
            "members": preview.get("participants_count"),
            "owner": preview.get("owner_phone") or preview.get("owner"),
            "provider": preview.get("provider"),
            "announce": preview.get("is_announce"),
            "locked": preview.get("is_locked"),
        },
    )
    phones = group_osint.extract_phones(preview)
    report["extractable_phones"] = phones
    if enrich and key and phones:
        members = {}
        for p in phones:
            members[p] = {
                "business": phone_osint.process_business_verification(p, key, quiet=True),
                "status": phone_osint.process_user_status(p, key, quiet=True),
            }
        report["enrichment"] = members
        ui.ok(f"Enrich su {len(phones)} numeri")
    path = out_dir / f"group_{parsed['code']}_{int(time.time())}.json"
    phone_osint.write_json_report(path, report)
    ui.ok(f"Report: {path}")


def flow_dump(kind: str, out_dir: Path) -> None:
    try:
        with ui.console.status(f"Dump {kind}..."):
            if kind == "groups":
                report = ops_waha.dump_groups(out_dir)
                rows = []
                groups = report.get("groups") or []
                if isinstance(groups, list):
                    for g in groups:
                        if not isinstance(g, dict):
                            continue
                        rows.append(
                            {
                                "id": g.get("id"),
                                "subject": g.get("subject") or g.get("name"),
                                "size": g.get("size") or g.get("participants_count"),
                                "owner": g.get("owner"),
                            }
                        )
                ui.table_from_dicts("Gruppi", rows, ["subject", "size", "owner", "id"])
            elif kind == "chats":
                report = ops_waha.dump_chats(out_dir)
                rows = []
                for c in report.get("chats") or []:
                    if not isinstance(c, dict):
                        continue
                    last = c.get("lastMessage") or {}
                    rows.append(
                        {
                            "name": c.get("name"),
                            "id": c.get("id"),
                            "last": (last.get("body") if isinstance(last, dict) else "") or "",
                        }
                    )
                ui.table_from_dicts("Chats", rows, ["name", "last", "id"])
            elif kind == "contacts":
                report = ops_waha.dump_contacts(out_dir)
                rows = []
                for c in report.get("contacts") or []:
                    if not isinstance(c, dict):
                        continue
                    rows.append(
                        {
                            "name": c.get("name") or c.get("pushname"),
                            "number": c.get("number"),
                            "id": c.get("id"),
                            "wa": c.get("isWAContact"),
                        }
                    )
                ui.table_from_dicts("Contatti", rows, ["name", "number", "wa", "id"])
            elif kind == "channels":
                search = ui.ask("Anche search RECOMMENDED? [y/N]", "N").lower() in {"y", "yes"}
                report = ops_waha.dump_channels(out_dir, search=search)
                rows = []
                for c in report.get("channels") or []:
                    if not isinstance(c, dict):
                        continue
                    rows.append(
                        {
                            "name": c.get("name"),
                            "role": c.get("role"),
                            "verified": c.get("verified"),
                            "invite": c.get("invite"),
                        }
                    )
                ui.table_from_dicts("Channels", rows, ["name", "role", "verified", "invite"])
            else:
                ui.err("kind sconosciuto")
                return
        ui.ok(f"Report: {report.get('report_path')}")
    except WahaError as e:
        ui.err(str(e))


def flow_presence_monitor(out_dir: Path) -> None:
    raw = ui.ask("Target (numeri o chatId, separati da virgola)")
    targets = [t.strip() for t in raw.split(",") if t.strip()]
    if not targets:
        ui.err("Nessun target")
        return
    duration = float(ui.ask("Durata secondi", "300"))
    interval = float(ui.ask("Intervallo poll secondi", "15"))

    def on_events(events):
        for ev in events:
            ui.console.print(
                f"[dim]{ev.state}[/dim] [cyan]{ev.participant}[/cyan] → [bold]{ev.state}[/bold]"
            )

    try:
        with ui.console.status("Presence monitor running..."):
            # status conflicts with live prints — run without wrapping status for clarity
            pass
        ui.console.print(
            f"[green]Monitoring {len(targets)} target per {duration}s (poll {interval}s)[/green]"
        )
        result = ops_waha.run_presence_monitor(
            targets,
            out_dir,
            duration_sec=duration,
            interval=interval,
            on_events=on_events,
        )
    except WahaError as e:
        ui.err(str(e))
        return

    ui.metrics_view(result.get("metrics") or {})
    ui.ok(f"JSONL: {result.get('store')}")
    ui.ok(f"Report: {result.get('report_path')}")


def flow_presence_metrics(out_dir: Path) -> None:
    default = ""
    presence_dir = out_dir / "presence"
    if presence_dir.exists():
        files = sorted(presence_dir.glob("presence_*.jsonl"), key=lambda p: p.stat().st_mtime)
        if files:
            default = str(files[-1])
    path_s = ui.ask("Path JSONL presence", default or str(presence_dir / "presence_XXX.jsonl"))
    path = Path(path_s)
    if not path.exists():
        ui.err(f"File non trovato: {path}")
        return
    report = ops_waha.presence_report_from_file(path)
    ui.console.print(f"Eventi: {report.get('events')}")
    ui.metrics_view(report.get("metrics") or {})
    out = out_dir / "presence" / f"metrics_recomputed_{int(time.time())}.json"
    phone_osint.write_json_report(out, report)
    ui.ok(f"Salvato: {out}")


def flow_health() -> None:
    try:
        report = ops_waha.waha_health()
    except WahaError as e:
        ui.err(str(e))
        return
    ui.print_jsonish("WAHA health", report)


def flow_messages(out_dir: Path) -> None:
    chat_id = ui.ask("chatId (numero o xxx@c.us / @g.us)")
    limit = int(ui.ask("Limit messaggi", "50"))
    try:
        with ui.console.status("Fetching messages..."):
            report = ops_waha.dump_messages(chat_id, out_dir, limit=limit)
    except WahaError as e:
        ui.err(str(e))
        return
    ui.print_jsonish("Messages", report.get("messages"), max_chars=5000)
    ui.ok(f"Report: {report.get('report_path')}")


def interactive(out_dir: Path) -> int:
    ui.show_banner()
    waha_ok, rapid_ok, detail = backend_status()
    ui.status_line(waha_ok, rapid_ok, detail)

    actions = {
        "1": lambda: flow_phone_rapidapi(out_dir),
        "2": lambda: flow_dossier(out_dir),
        "3": lambda: flow_group_fallback(out_dir),
        "4": lambda: flow_dump("groups", out_dir),
        "5": lambda: flow_dump("chats", out_dir),
        "6": lambda: flow_dump("contacts", out_dir),
        "7": lambda: flow_dump("channels", out_dir),
        "8": lambda: flow_presence_monitor(out_dir),
        "9": lambda: flow_presence_metrics(out_dir),
        "10": flow_health,
        "11": lambda: flow_messages(out_dir),
    }

    while True:
        ui.main_menu()
        choice = ui.ask("Seleziona", "0")
        if choice in {"0", "q", "exit"}:
            ui.console.print("[dim]bye[/dim]")
            return 0
        action = actions.get(choice)
        if not action:
            ui.err("Opzione non valida")
            continue
        try:
            action()
        except KeyboardInterrupt:
            ui.warn("Interrotto")
        except Exception as e:
            ui.err(f"Errore: {e}")
        ui.console.print()


# ── CLI ──────────────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="WhatsApp OSINT suite (RapidAPI + WAHA)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s
  %(prog)s --dossier -p 393331234567
  %(prog)s --presence -p 393331234567 --duration 600 --interval 10
  %(prog)s --waha-groups --json
  %(prog)s -l 'https://chat.whatsapp.com/XXXX' --json
  %(prog)s -p 393331234567 -q business --json
        """.strip(),
    )
    p.add_argument("-p", "--phone", help="Phone / target")
    p.add_argument("-f", "--phones-file", type=Path)
    p.add_argument("-l", "--link", help="Group invite URL/code")
    p.add_argument("--links-file", type=Path)
    p.add_argument("-q", "--query", choices=sorted(phone_osint.KEY_TO_CHOICE.keys()))
    p.add_argument("-a", "--all", action="store_true")
    p.add_argument("-o", "--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    p.add_argument("--json", dest="json_out", action="store_true")
    p.add_argument("--quiet", action="store_true")
    p.add_argument("--no-banner", action="store_true")
    p.add_argument("--enrich-members", action="store_true")
    p.add_argument(
        "--group-provider",
        choices=["waha", "whapi", "wasender", "wapito", "wapio"],
    )

    # WAHA ops
    p.add_argument("--dossier", action="store_true", help="Full WAHA (+RapidAPI) dossier")
    p.add_argument("--presence", action="store_true", help="Run presence monitor")
    p.add_argument("--presence-report", type=Path, help="Recompute metrics from JSONL")
    p.add_argument("--duration", type=float, default=300, help="Presence monitor seconds")
    p.add_argument("--interval", type=float, default=15, help="Presence poll interval")
    p.add_argument("--waha-health", action="store_true")
    p.add_argument("--waha-groups", action="store_true")
    p.add_argument("--waha-chats", action="store_true")
    p.add_argument("--waha-contacts", action="store_true")
    p.add_argument("--waha-channels", action="store_true")
    p.add_argument("--waha-messages", action="store_true")
    p.add_argument("--chat-id", help="chatId for --waha-messages")
    p.add_argument("--limit", type=int, default=50)
    return p


def emit(report: Any, args: argparse.Namespace, path_key: str = "report_path") -> int:
    if isinstance(report, dict) and report.get(path_key) and not args.quiet:
        ui.ok(str(report[path_key]))
    if args.json_out:
        print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
    return 0 if not isinstance(report, dict) or report.get("ok", True) else 1


def cli(args: argparse.Namespace) -> int:
    out_dir = ensure_out(args.output_dir)
    if not args.no_banner and not args.quiet:
        ui.show_banner()
        waha_ok, rapid_ok, detail = backend_status()
        ui.status_line(waha_ok, rapid_ok, detail)

    # Presence report recompute
    if args.presence_report:
        report = ops_waha.presence_report_from_file(args.presence_report)
        if not args.quiet:
            ui.metrics_view(report.get("metrics") or {})
        return emit(report, args)

    if args.waha_health:
        try:
            return emit(ops_waha.waha_health(), args)
        except WahaError as e:
            ui.err(str(e))
            return 1

    if args.dossier:
        if not args.phone:
            ui.err("--dossier richiede -p/--phone")
            return 2
        key = phone_osint.load_rapidapi_key()
        try:
            report = ops_waha.build_dossier(
                args.phone, out_dir, rapidapi_key=key, enrich_rapidapi=bool(key)
            )
        except WahaError as e:
            ui.err(str(e))
            return 1
        if not args.quiet:
            ui.kv_panel("Dossier", {"phone": report.get("phone"), "path": report.get("report_path")})
        return emit(report, args)

    if args.presence:
        targets: list[str] = []
        if args.phone:
            targets.append(args.phone)
        if args.phones_file:
            targets.extend(phone_osint.load_phones(None, args.phones_file))
        if not targets:
            ui.err("--presence richiede -p o -f")
            return 2
        try:
            report = ops_waha.run_presence_monitor(
                targets, out_dir, duration_sec=args.duration, interval=args.interval
            )
        except WahaError as e:
            ui.err(str(e))
            return 1
        if not args.quiet:
            ui.metrics_view(report.get("metrics") or {})
        return emit(report, args)

    if args.waha_groups:
        try:
            return emit(ops_waha.dump_groups(out_dir, limit=args.limit), args)
        except WahaError as e:
            ui.err(str(e))
            return 1
    if args.waha_chats:
        try:
            return emit(ops_waha.dump_chats(out_dir, limit=args.limit), args)
        except WahaError as e:
            ui.err(str(e))
            return 1
    if args.waha_contacts:
        try:
            return emit(ops_waha.dump_contacts(out_dir, limit=max(args.limit, 100)), args)
        except WahaError as e:
            ui.err(str(e))
            return 1
    if args.waha_channels:
        try:
            return emit(ops_waha.dump_channels(out_dir, search=True), args)
        except WahaError as e:
            ui.err(str(e))
            return 1
    if args.waha_messages:
        chat_id = args.chat_id or args.phone
        if not chat_id:
            ui.err("--waha-messages richiede --chat-id o -p")
            return 2
        try:
            return emit(ops_waha.dump_messages(chat_id, out_dir, limit=args.limit), args)
        except WahaError as e:
            ui.err(str(e))
            return 1

    # Group mode
    if args.link or args.links_file:
        if args.group_provider:
            os.environ["GROUP_PROVIDER"] = args.group_provider
        links = group_osint.load_links(args.link, args.links_file)
        key = phone_osint.load_rapidapi_key() if args.enrich_members else None
        reports = []
        for raw in links:
            # Prefer WAHA direct if configured and provider not forced elsewhere
            if WahaConfig.from_env() and (args.group_provider in (None, "waha")):
                try:
                    reports.append(ops_waha.group_preview_waha(raw, out_dir))
                    continue
                except WahaError:
                    pass
            # generic providers
            try:
                parsed = group_osint.parse_invite_input(raw)
                cfg = group_osint.detect_provider()
                if not cfg:
                    raise group_osint.GroupProviderError("No group provider configured")
                preview = group_osint.fetch_invite_preview(parsed["code"], cfg)
                rep = {"ok": True, "preview": preview, "invite_code": parsed["code"]}
                if args.enrich_members and key:
                    phones = group_osint.extract_phones(preview)
                    rep["enrichment"] = {
                        p: phone_osint.process_business_verification(p, key, quiet=True)
                        for p in phones
                    }
                path = out_dir / f"group_{parsed['code']}_{int(time.time())}.json"
                phone_osint.write_json_report(path, rep)
                rep["report_path"] = str(path)
                reports.append(rep)
            except Exception as e:
                reports.append({"ok": False, "input": raw, "error": str(e)})
        payload = reports[0] if len(reports) == 1 else {"ok": all(r.get("ok") for r in reports), "reports": reports}
        return emit(payload, args)

    # Phone RapidAPI CLI
    if args.phone or args.phones_file or args.query or args.all:
        key = phone_osint.load_rapidapi_key()
        if not key:
            ui.err("RAPIDAPI_KEY mancante")
            return 2
        phones = phone_osint.load_phones(args.phone, args.phones_file)
        if not phones:
            ui.err("Serve -p/--phone o -f")
            return 2
        if args.all:
            choices = list(phone_osint.ENDPOINTS.keys())
        elif args.query:
            choices = [phone_osint.KEY_TO_CHOICE[args.query]]
        else:
            ui.err("Serve -q/--query o --all")
            return 2
        all_reports = []
        for phone in phones:
            if args.all or len(choices) > 1:
                bundle = phone_osint.run_all(phone, key, out_dir, quiet=True)
                path = out_dir / f"report_{phone}_{int(time.time())}.json"
                phone_osint.write_json_report(path, bundle)
                bundle["report_path"] = str(path)
                all_reports.append(bundle)
            else:
                result = phone_osint.run_query(choices[0], phone, key, out_dir, quiet=True)
                path = out_dir / f"report_{phone}_{phone_osint.ENDPOINTS[choices[0]]['key']}_{int(time.time())}.json"
                phone_osint.write_json_report(path, result)
                result["report_path"] = str(path)
                all_reports.append(result)
                if not args.quiet:
                    print_phone_result(choices[0], result)
        payload = all_reports[0] if len(all_reports) == 1 else {"reports": all_reports}
        return emit(payload, args)

    return interactive(out_dir)


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    ensure_out(args.output_dir)
    # If no CLI flags → interactive
    cli_flags = [
        args.phone, args.phones_file, args.link, args.links_file, args.query, args.all,
        args.dossier, args.presence, args.presence_report, args.waha_health,
        args.waha_groups, args.waha_chats, args.waha_contacts, args.waha_channels,
        args.waha_messages,
    ]
    if not any(cli_flags):
        return interactive(args.output_dir)
    return cli(args)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        ui.warn("Interrupted")
        raise SystemExit(130)
