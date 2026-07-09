"""
production_engine/monitoring/dashboard.py
==========================================
Rich terminal dashboard for the Contact Enrichment Engine.

Provides detailed provider-level metrics, API cost tracking, cache statistics,
profiler metrics, and adaptive worker pool info.
"""

from __future__ import annotations

import asyncio
import time
from typing import Optional

from ..config.settings import settings
from ..monitoring.metrics import MetricsCollector, MetricsSnapshot

# Try to import Rich; degrade gracefully
try:
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
    _RICH_AVAILABLE = True
except ImportError:
    _RICH_AVAILABLE = False


def _fmt_time(seconds: Optional[float]) -> str:
    if seconds is None or seconds < 0:
        return "N/A"
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _build_rich_layout(snap: MetricsSnapshot) -> Panel:
    from rich.text import Text
    text = _plain_dashboard(snap)
    return Panel(
        Text(text),
        title="[bold green]⚡ GEMINI VC CONTACT HARVESTER [/bold green]",
        border_style="green",
    )


def _plain_dashboard(snap: MetricsSnapshot) -> str:
    start_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(snap.start_time))
    elapsed_str = _fmt_time(snap.elapsed_seconds)
    eta_str = _fmt_time(snap.eta_seconds)
    progress_str = f"{snap.rows_processed}/{snap.rows_total} ({snap.completion_pct:.1f}%)"
    rows_min_str = f"{snap.rows_per_minute:.2f}"
    
    avg_time = (snap.elapsed_seconds / snap.rows_processed) if snap.rows_processed else 0.0
    avg_time_str = f"{avg_time:.2f}s"
    
    api_failures = sum(snap.ai_failures.values())
    
    emails_phones_str = f" Emails Found:        {snap.emails_found:<10} Phones Found:        {snap.phones_found}"
    if snap.recent_saved_rows:
        recent_saved_str = f"{snap.recent_saved_rows[0]} - {snap.recent_saved_rows[-1]}"
    else:
        recent_saved_str = "None"
    
    active_apis_str = ", ".join(f"{k}: {v}" for k, v in snap.ai_calls.items() if v > 0)
    if not active_apis_str:
        active_apis_str = "None"

    lines = [
        "-" * 70,
        "      GEMINI VC CONTACT HARVESTER - HIGH-PERFORMANCE DASHBOARD",
        "-" * 70,
        f" Start time: {start_str:<26} Elapsed: {elapsed_str}",
        f" Progress:   {progress_str:<26} ETA:     {eta_str}",
        f" Rows/Min:   {rows_min_str:<26} Avg Time: {avg_time_str}",
        "-" * 70,
        f" SUCCESSFUL (Saved):  {snap.rows_success:<10} SKIPPED (No Contact): {snap.rows_skipped}",
        f" FAILED (Errors):     {snap.rows_failed:<10} RETRIES:             {snap.total_retries}",
        f" API FAILURES:        {api_failures:<10}",
        f" Active APIs:         {active_apis_str}",
        emails_phones_str,
        f" Recent Saved Rows:  {recent_saved_str}",
        "-" * 70,
        " Worker Statuses:"
    ]
    
    for idx, state in snap.worker_states.items():
        entity = state.entity if state.entity else "Idle"
        if len(entity) > 40:
            entity = entity[:37] + "..."
        lines.append(f"   Worker {idx + 1}: {state.status} Row {state.row_id} ({entity})")
        
    lines.append("======================================================================")
    lines.append(" Press Ctrl+C to Stop processing safely and save progress.")
    return "\n".join(lines)


def write_html_dashboard(snap: MetricsSnapshot) -> None:
    """Writes a self-contained, live-reloading HTML dashboard page to the logs folder."""
    worker_states = []
    for idx, state in snap.worker_states.items():
        worker_states.append({
            "id": idx + 1,
            "status": state.status,
            "row_id": state.row_id,
            "entity": state.entity,
        })

    data = {
        "progress_pct": round(snap.completion_pct, 1),
        "processed": snap.rows_processed,
        "total": snap.rows_total,
        "remaining": snap.rows_remaining,
        "elapsed": _fmt_time(snap.elapsed_seconds),
        "eta": _fmt_time(snap.eta_seconds),
        "speed": round(snap.rows_per_minute, 2),
        "success": snap.rows_success,
        "skipped": snap.rows_skipped,
        "failed": snap.rows_failed,
        "retries": snap.total_retries,
        "emails_found": snap.emails_found,
        "phones_found": snap.phones_found,
        "cache_hits": snap.cache_hits,
        "search_hits": snap.search_calls,
        "worker_states": worker_states,
        "providers": {
            name: {
                "calls": snap.ai_calls.get(name, 0),
                "failures": snap.ai_failures.get(name, 0),
                "avg_latency": snap.ai_avg_latency.get(name, 0.0)
            }
            for name in ["gemini_api", "openai", "deepseek", "groq", "gemini_browser"]
            if name in snap.ai_calls or name in snap.ai_failures
        }
    }

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta http-equiv="refresh" content="2">
    <title>CEE Live Dashboard</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@300;400;500;600;700&display=swap" rel="stylesheet">
    <style>
        body {{
            font-family: 'Plus Jakarta Sans', sans-serif;
            background-color: #0b0f19;
            color: #f1f5f9;
        }}
        .glass-panel {{
            background: rgba(17, 24, 39, 0.7);
            backdrop-filter: blur(12px);
            border: 1px solid rgba(255, 255, 255, 0.08);
            box-shadow: 0 8px 32px 0 rgba(0, 0, 0, 0.37);
        }}
        .brand-gradient {{
            background: linear-gradient(135deg, #10b981 0%, #059669 100%);
        }}
    </style>
</head>
<body class="p-8 max-w-7xl mx-auto">
    <header class="flex justify-between items-center mb-8 border-b border-gray-800 pb-5">
        <div>
            <h1 class="text-3xl font-extrabold tracking-tight bg-clip-text text-transparent bg-gradient-to-r from-emerald-400 to-teal-200">
                Contact Enrichment Engine
            </h1>
            <p class="text-gray-400 text-sm mt-1">Live Processing Metrics Dashboard v2.5</p>
        </div>
        <div class="flex items-center gap-4">
            <span class="flex h-3 w-3 relative">
                <span class="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                <span class="relative inline-flex rounded-full h-3 w-3 bg-emerald-500"></span>
            </span>
            <span class="text-xs font-semibold text-emerald-400 tracking-wider uppercase bg-emerald-950/50 px-3 py-1 rounded-full border border-emerald-900/50">
                Live Monitoring
            </span>
        </div>
    </header>

    <div class="grid grid-cols-1 md:grid-cols-4 gap-6 mb-8">
        <!-- Progress Bar Card -->
        <div class="md:col-span-2 glass-panel rounded-2xl p-6 relative overflow-hidden">
            <div class="flex justify-between items-center mb-4">
                <span class="text-sm font-semibold text-gray-400">Total Completion Progress</span>
                <span class="text-2xl font-black text-emerald-400">{data["progress_pct"]}%</span>
            </div>
            <div class="w-full bg-gray-900 rounded-full h-3.5 mb-2 overflow-hidden border border-gray-800">
                <div class="brand-gradient h-3.5 rounded-full transition-all duration-500" style="width: {data["progress_pct"]}%"></div>
            </div>
            <div class="flex justify-between text-xs text-gray-500 mt-2 font-medium">
                <span>Processed: {data["processed"]:,}</span>
                <span>Total backlog: {data["total"]:,}</span>
            </div>
        </div>

        <!-- Timer Card -->
        <div class="glass-panel rounded-2xl p-6">
            <span class="text-sm font-semibold text-gray-400 block mb-2">Elapsed / ETA Time</span>
            <div class="text-2xl font-bold text-gray-100 mb-1">{data["elapsed"]}</div>
            <div class="text-xs text-emerald-400 font-semibold flex items-center gap-1">
                <span>Remaining ETA: {data["eta"]}</span>
            </div>
        </div>

        <!-- Speed Card -->
        <div class="glass-panel rounded-2xl p-6">
            <span class="text-sm font-semibold text-gray-400 block mb-2">Processing Speed</span>
            <div class="text-2xl font-bold text-emerald-400 mb-1">{data["speed"]} <span class="text-xs font-medium text-gray-400">rows/min</span></div>
            <div class="text-xs text-gray-500 font-medium">
                Average processing rate
            </div>
        </div>
    </div>

    <div class="grid grid-cols-1 lg:grid-cols-3 gap-8">
        <!-- Stats and Discovery -->
        <div class="lg:col-span-2 flex flex-col gap-6">
            <div class="glass-panel rounded-2xl p-6">
                <h2 class="text-lg font-bold mb-4 text-gray-200 border-b border-gray-800 pb-2">Pipeline Summary</h2>
                <div class="grid grid-cols-2 sm:grid-cols-4 gap-4">
                    <div class="bg-gray-950/40 p-4 rounded-xl border border-gray-900">
                        <span class="text-xs text-gray-500 block">SUCCESSFUL</span>
                        <span class="text-xl font-bold text-emerald-400">{data["success"]:,}</span>
                    </div>
                    <div class="bg-gray-950/40 p-4 rounded-xl border border-gray-900">
                        <span class="text-xs text-gray-500 block">SKIPPED</span>
                        <span class="text-xl font-bold text-yellow-500">{data["skipped"]:,}</span>
                    </div>
                    <div class="bg-gray-950/40 p-4 rounded-xl border border-gray-900">
                        <span class="text-xs text-gray-500 block">FAILED</span>
                        <span class="text-xl font-bold text-red-500">{data["failed"]:,}</span>
                    </div>
                    <div class="bg-gray-950/40 p-4 rounded-xl border border-gray-900">
                        <span class="text-xs text-gray-500 block">RETRIES</span>
                        <span class="text-xl font-bold text-teal-400">{data["retries"]:,}</span>
                    </div>
                </div>
            </div>

            <div class="glass-panel rounded-2xl p-6">
                <h2 class="text-lg font-bold mb-4 text-gray-200 border-b border-gray-800 pb-2">Active Workers Status</h2>
                <div class="overflow-x-auto">
                    <table class="w-full text-left text-sm text-gray-300">
                        <thead>
                            <tr class="text-gray-500 text-xs border-b border-gray-800 uppercase">
                                <th class="pb-2">Worker ID</th>
                                <th class="pb-2">Current Activity</th>
                                <th class="pb-2">Target Row</th>
                                <th class="pb-2">Target Entity</th>
                            </tr>
                        </thead>
                        <tbody class="divide-y divide-gray-800">
                            {"".join(f'<tr class="hover:bg-gray-900/30"><td class="py-2.5 font-semibold text-emerald-400">Worker {w["id"]}</td><td class="py-2.5"><span class="bg-emerald-950/50 text-emerald-400 border border-emerald-900/40 px-2 py-0.5 rounded text-xs font-semibold uppercase">{w["status"]}</span></td><td class="py-2.5 text-gray-400">Row {w["row_id"]}</td><td class="py-2.5 font-medium">{w["entity"] or "Idle..."}</td></tr>' for w in data["worker_states"]) or '<tr><td colspan="4" class="py-4 text-center text-gray-500">No active workers running</td></tr>'}
                        </tbody>
                    </table>
                </div>
            </div>
        </div>

        <!-- Sidebar / AI API Stats -->
        <div class="flex flex-col gap-6">
            <div class="glass-panel rounded-2xl p-6">
                <h2 class="text-lg font-bold mb-4 text-gray-200 border-b border-gray-800 pb-2">Contact Discovery Hits</h2>
                <div class="flex flex-col gap-3">
                    <div class="flex justify-between items-center bg-emerald-950/20 p-3.5 rounded-xl border border-emerald-900/30">
                        <span class="text-sm font-medium text-gray-300">Emails Extracted</span>
                        <span class="text-xl font-bold text-emerald-400">{data["emails_found"]:,}</span>
                    </div>
                    <div class="flex justify-between items-center bg-teal-950/20 p-3.5 rounded-xl border border-teal-900/30">
                        <span class="text-sm font-medium text-gray-300">Phones Extracted</span>
                        <span class="text-xl font-bold text-teal-400">{data["phones_found"]:,}</span>
                    </div>
                    <div class="flex justify-between items-center bg-gray-900/40 p-3.5 rounded-xl border border-gray-800">
                        <span class="text-sm font-medium text-gray-300">L2 Cache Hits</span>
                        <span class="text-xl font-bold text-purple-400">{data["cache_hits"]:,}</span>
                    </div>
                </div>
            </div>

            <div class="glass-panel rounded-2xl p-6">
                <h2 class="text-lg font-bold mb-4 text-gray-200 border-b border-gray-800 pb-2">AI Provider Calls</h2>
                <div class="flex flex-col gap-3">
                    {"".join(f'<div class="flex justify-between items-center border-b border-gray-800/50 pb-2"><div class="flex flex-col"><span class="text-sm font-semibold uppercase text-gray-300">{name}</span><span class="text-xs text-gray-500">Failures: {stats["failures"]}</span></div><span class="text-md font-bold text-emerald-400">{stats["calls"]} calls</span></div>' for name, stats in data["providers"].items()) or '<span class="text-gray-500 text-sm">No provider stats recorded yet.</span>'}
                </div>
            </div>
        </div>
    </div>
</body>
</html>"""
    try:
        html_path = settings.log_abs_dir / "dashboard.html"
        html_path.write_text(html, encoding="utf-8")
    except Exception:
        pass


async def run_dashboard(collector: MetricsCollector, plain_mode: bool = False) -> None:
    import os
    os.system("cls" if os.name == "nt" else "clear")
    
    refresh = settings.DASHBOARD_REFRESH_RATE
    rich_active = _RICH_AVAILABLE and not plain_mode

    if rich_active:
        console = Console()
        try:
            from rich.live import Live
            # Remove screen=True so it renders inline in VS Code terminal without clearing/hijacking
            with Live(console=console, refresh_per_second=1 / refresh) as live:
                while True:
                    snap = await collector.snapshot()
                    write_html_dashboard(snap)
                    live.update(_build_rich_layout(snap))
                    await asyncio.sleep(refresh)
        except asyncio.CancelledError:
            pass
        except Exception:
            # Fallback on Rich failure
            rich_active = False

    if not rich_active:
        import os
        try:
            while True:
                snap = await collector.snapshot()
                write_html_dashboard(snap)
                os.system("cls" if os.name == "nt" else "clear")
                print(_plain_dashboard(snap))
                await asyncio.sleep(refresh)
        except asyncio.CancelledError:
            pass
