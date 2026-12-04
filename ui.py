#!/usr/bin/env python3
"""Rich terminal UI helpers for WhatsApp OSINT.

Author: Hackerpunk — PhD Curzi Fernando Lucio (hackerpunk.it)
"""

from __future__ import annotations

from typing import Any, Iterable

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.tree import Tree

console = Console()


BANNER = r"""
 ██╗    ██╗██╗  ██╗ █████╗ ████████╗███████╗     ██████╗ ███████╗██╗███╗   ██╗████████╗
 ██║    ██║██║  ██║██╔══██╗╚══██╔══╝██╔════╝    ██╔═══██╗██╔════╝██║████╗  ██║╚══██╔══╝
 ██║ █╗ ██║███████║███████║   ██║   ███████╗    ██║   ██║███████╗██║██╔██╗ ██║   ██║
 ██║███╗██║██╔══██║██╔══██║   ██║   ╚════██║    ██║   ██║╚════██║██║██║╚██╗██║   ██║
 ╚███╔███╔╝██║  ██║██║  ██║   ██║   ███████║    ╚██████╔╝███████║██║██║ ╚████║   ██║
  ╚══╝╚══╝ ╚═╝  ╚═╝╚═╝  ╚═╝   ╚═╝   ╚══════╝     ╚═════╝ ╚══════╝╚═╝╚═╝  ╚═══╝   ╚═╝
"""


AUTHOR = "Hackerpunk — PhD Curzi Fernando Lucio"


def show_banner(subtitle: str = "Authorized lab OSINT suite · RapidAPI + WAHA") -> None:
    text = Text(BANNER, style="bold green")
    console.print(text)
    console.print(
        Panel(
            f"[bold]{subtitle}[/bold]\n"
            "[dim]Phone intel · Group invite · Presence metrics · Contacts/Chats/Channels[/dim]\n"
            f"[bold cyan]Author:[/bold cyan] {AUTHOR}  ·  hackerpunk.it",
            border_style="green",
            box=box.ROUNDED,
        )
    )


def status_line(waha_ok: bool, rapid_ok: bool, waha_detail: str = "") -> None:
    table = Table(box=box.SIMPLE, show_header=False, padding=(0, 1))
    table.add_column("k", style="cyan")
    table.add_column("v")
    table.add_row(
        "WAHA",
        f"[green]ONLINE[/green] {waha_detail}" if waha_ok else "[red]OFFLINE / non configurato[/red]",
    )
    table.add_row(
        "RapidAPI",
        "[green]KEY OK[/green]" if rapid_ok else "[yellow]KEY mancante[/yellow]",
    )
    console.print(Panel(table, title="Backend status", border_style="blue", box=box.ROUNDED))


def main_menu() -> None:
    table = Table(
        title="Menu principale",
        box=box.ROUNDED,
        border_style="cyan",
        show_lines=False,
    )
    table.add_column("#", style="bold yellow", width=4)
    table.add_column("Modulo", style="bold")
    table.add_column("Descrizione", style="dim")

    rows = [
        ("1", "Phone RapidAPI", "Foto / status / business / devices / privacy / OSINT"),
        ("2", "WAHA Dossier", "check-exists + about + pic + presence + enrich RapidAPI"),
        ("3", "Group invite", "Preview chat.whatsapp.com (WAHA/hosted)"),
        ("4", "I miei gruppi", "Dump gruppi della sessione WAHA"),
        ("5", "Chats overview", "Ultime chat / last message"),
        ("6", "Contatti", "Export contatti WAHA"),
        ("7", "Channels", "Lista / search canali"),
        ("8", "Presence monitor", "Tracking online/offline + log JSONL"),
        ("9", "Presence metrics", "Fasce diurne/pomeridiane/notturne + heatmap"),
        ("10", "WAHA health", "Session / me / server status"),
        ("11", "Chat messages", "Ultimi messaggi di un chatId (lab)"),
        ("0", "Esci", ""),
    ]
    for r in rows:
        table.add_row(*r)
    console.print(table)


def kv_panel(title: str, data: dict[str, Any], border: str = "green") -> None:
    table = Table(box=box.SIMPLE, show_header=False)
    table.add_column("k", style="cyan", no_wrap=True)
    table.add_column("v")
    for k, v in data.items():
        if v is None or v == "":
            continue
        table.add_row(str(k), str(v))
    console.print(Panel(table, title=title, border_style=border, box=box.ROUNDED))


def print_jsonish(title: str, payload: Any, max_chars: int = 4000) -> None:
    import json

    text = json.dumps(payload, indent=2, ensure_ascii=False)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n… [truncated]"
    console.print(Panel(text, title=title, border_style="magenta", box=box.ROUNDED))


def table_from_dicts(title: str, rows: Iterable[dict[str, Any]], columns: list[str]) -> None:
    table = Table(title=title, box=box.ROUNDED, border_style="cyan")
    for col in columns:
        table.add_column(col)
    count = 0
    for row in rows:
        table.add_row(*[str(row.get(c, ""))[:80] for c in columns])
        count += 1
        if count >= 40:
            break
    if count == 0:
        console.print(f"[yellow]Nessun dato per {title}[/yellow]")
        return
    if count >= 40:
        console.print("[dim]mostrati i primi 40 risultati[/dim]")
    console.print(table)


def metrics_view(metrics: dict[str, Any]) -> None:
    targets = metrics.get("targets") or {}
    if not targets:
        console.print("[yellow]Nessuna metrica presence disponibile[/yellow]")
        return

    for target, data in targets.items():
        tree = Tree(f"[bold green]{target}[/bold green]")
        tree.add(f"samples: {data.get('samples')} · transitions: {data.get('transitions')}")
        tree.add(
            f"online: {data.get('online_minutes')} min "
            f"(ratio={data.get('online_ratio')}) · sessions={data.get('session_count')}"
        )
        tree.add(f"dominant band: [bold]{data.get('dominant_band')}[/bold]")
        bands = tree.add("fasce orarie")
        for name, band in (data.get("bands") or {}).items():
            bands.add(
                f"{name}: {band.get('online_minutes')} min · samples={band.get('samples')}"
            )
        heatmap = data.get("hourly_online_minutes") or []
        if heatmap:
            from presence_monitor import ascii_heatmap

            tree.add("heatmap UTC:\n" + ascii_heatmap(heatmap))
        console.print(Panel(tree, border_style="green", box=box.ROUNDED))


def ok(msg: str) -> None:
    console.print(f"[green]✔[/green] {msg}")


def warn(msg: str) -> None:
    console.print(f"[yellow]![/yellow] {msg}")


def err(msg: str) -> None:
    console.print(f"[red]✘[/red] {msg}")


def ask(prompt: str, default: str | None = None) -> str:
    suffix = f" [{default}]" if default else ""
    value = console.input(f"[cyan]{prompt}{suffix}: [/cyan]").strip()
    if not value and default is not None:
        return default
    return value
