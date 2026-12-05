"""Read-only HTML views of the M13 data (Guide §7: "a page reading /metrics").

The JSON endpoints stay the source of truth; these pages only render them for people.
"""

from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Any

from services.common.schemas.idea_run import TraceRecordSchema

_STYLE = """
body { font-family: system-ui, sans-serif; margin: 24px; color: #1f2933; background: #f7f8fa; }
h1 { font-size: 22px; margin: 0 0 4px; } h2 { font-size: 16px; margin: 24px 0 8px; }
.sub { color: #52606d; font-size: 13px; margin-bottom: 16px; }
.tiles { display: flex; gap: 12px; flex-wrap: wrap; }
.tile { background: #fff; border: 1px solid #d9e2ec; border-radius: 8px; padding: 10px 14px;
        min-width: 150px; }
.tile .v { font-size: 22px; font-weight: 600; } .tile .k { font-size: 12px; color: #52606d; }
table { border-collapse: collapse; background: #fff; font-size: 13px; }
th, td { border: 1px solid #d9e2ec; padding: 5px 8px; text-align: left; vertical-align: top; }
th { background: #eef2f7; } td.num { text-align: right; font-variant-numeric: tabular-nums; }
.alert { color: #b42318; font-weight: 600; } .ok { color: #157f3b; font-weight: 600; }
a { color: #1d4ed8; }
"""


def _page(title: str, subtitle: str, body: str) -> str:
    return (
        f"<!doctype html><html><head><meta charset='utf-8'><title>{escape(title)}</title>"
        f"<style>{_STYLE}</style></head><body><h1>{escape(title)}</h1>"
        f"<div class='sub'>{subtitle}</div>{body}</body></html>"
    )


def _tile(key: str, value: Any) -> str:
    return (
        f"<div class='tile'><div class='v'>{escape(str(value))}</div>"
        f"<div class='k'>{key}</div></div>"
    )


def _table(headers: list[str], rows: list[list[Any]], numeric: set[int] | None = None) -> str:
    numeric = numeric or set()
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join(
        "<tr>"
        + "".join(
            f"<td{' class=num' if i in numeric else ''}>{escape(str(c))}</td>"
            for i, c in enumerate(row)
        )
        + "</tr>"
        for row in rows
    )
    return f"<table><tr>{head}</tr>{body}</table>"


def recent_run_ids(traces_dir: str, limit: int = 10) -> list[str]:
    path = Path(traces_dir)
    if not path.exists():
        return []
    files = sorted(path.glob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)
    return [f.stem for f in files[:limit]]


def _drift_section(drift: dict[str, Any]) -> str:
    labels = sorted(set(drift["baseline_distribution"]) | set(drift["current_distribution"]))
    shift = _table(
        ["verdict", "baseline", "current", "shift"],
        [
            [
                lbl,
                drift["baseline_distribution"].get(lbl, 0.0),
                drift["current_distribution"].get(lbl, 0.0),
                drift["distribution_shift"].get(lbl, 0.0),
            ]
            for lbl in labels
        ],
        numeric={1, 2, 3},
    )
    alert = (
        "<span class='alert'>DRIFT ALERT</span>"
        if drift["drift_alert"]
        else "<span class='ok'>no drift alert</span>"
    )
    return (
        f"<div class='sub'>{alert} · cards {drift['total_cards']} · newest "
        f"card {escape(str(drift['newest_card_published_at']))} (age "
        f"{escape(str(drift['freshness_age_days']))} days) · niches covered "
        f"{drift['covered_niches']} of {drift['total_niches']}</div>{shift}"
    )


def render_drift(drift: dict[str, Any]) -> str:
    return _page(
        "Drift report (M13)",
        f"Generated {escape(str(drift['generated_at']))} · data freshness, niche coverage and "
        "shift of the verdict distribution against the baseline · JSON: /drift",
        _drift_section(drift),
    )


def render_dashboard(dash: dict[str, Any], drift: dict[str, Any], runs: list[str]) -> str:
    tiles = "".join(
        [
            _tile("verdicts", dash["verdicts_total"]),
            _tile("cost per verdict (USD)", f"{dash['cost_per_verdict_usd']:.6f}"),
            _tile("total cost (USD)", f"{dash['total_cost_usd']:.4f}"),
            _tile("cache hit rate", f"{dash['cache_hit_rate']:.2%}"),
            _tile("fallbacks", dash["fallbacks_total"]),
            _tile("approvals", dash["approvals_total"]),
            _tile("blocked injections", dash["blocked_injections_total"]),
            _tile("trace steps", dash["total_trace_steps"]),
            _tile("steps with errors", dash["trace_errors_count"]),
        ]
    )
    latency = _table(
        ["agent", "avg latency (ms)"],
        [[a, v] for a, v in dash["avg_latency_ms_by_agent"].items()],
        numeric={1},
    )
    verdicts = _table(
        ["verdict", "count"], [[k, v] for k, v in sorted(dash["verdict_distribution"].items())],
        numeric={1},
    )
    drift_html = _drift_section(drift)
    run_links = "".join(
        f"<li><a href='runs/{escape(r)}/trace/page'>{escape(r)}</a></li>" for r in runs
    )
    body = (
        f"<h2>Agents</h2><div class='tiles'>{tiles}</div>"
        f"<h2>Latency per agent</h2>{latency}"
        f"<h2>Verdict distribution</h2>{verdicts}"
        f"<h2>Drift report</h2>{drift_html}"
        f"<h2>Recent runs</h2><ul>{run_links or '<li>none</li>'}</ul>"
    )
    return _page(
        "AgenticOps dashboard (M13)",
        f"Generated {escape(str(drift['generated_at']))} · JSON: /dashboard, /drift, /metrics",
        body,
    )


def render_trace(run_id: str, records: list[TraceRecordSchema]) -> str:
    rows = [
        [
            r.step_id,
            r.parent_step if r.parent_step is not None else "",
            r.agent,
            r.kind,
            r.tool or "",
            r.output[:90],
            r.tokens_in + r.tokens_out,
            f"{r.cost_usd:.5f}",
            r.latency_ms,
            r.model or "",
            "yes" if r.cache_hit else "",
            (r.error or "")[:60],
        ]
        for r in records
    ]
    total_cost = sum(r.cost_usd for r in records)
    total_tokens = sum(r.tokens_in + r.tokens_out for r in records)
    table = _table(
        ["step", "parent", "agent", "kind", "tool", "output", "tokens", "cost USD", "ms",
         "model", "cache", "error"],
        rows,
        numeric={0, 1, 6, 7, 8},
    )
    return _page(
        f"Run trace {run_id}",
        f"{len(records)} steps · {total_tokens} tokens · ${total_cost:.5f} · "
        f"JSON: /runs/{escape(run_id)}/trace",
        table if records else "<p>No trace records for this run.</p>",
    )
