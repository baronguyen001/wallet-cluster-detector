"""Render an audit as Markdown or as one self-contained HTML page (no scripts, no network)."""

from __future__ import annotations

from html import escape
from typing import Any

VERDICTS = {
    "not_enough_data": "Not enough signals in each group to compare them.",
    "no_clear_difference": "No clear difference between the two groups.",
    "a_better": "Signals with no link found did better.",
    "b_better": "Signals with linked wallets did better.",
}
GROUPS = {
    "linked": "linked wallets",
    "no_link_found": "no link found",
    "unresolved": "too little data to check",
}


def pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:+.1f}%"


def _stats_cells(name: str, s: dict[str, Any]) -> list[str]:
    win = "n/a" if s["win_rate"] is None else f"{s['win_rate'] * 100:.0f}%"
    interval = "n/a" if s["n"] == 0 else f"{pct(s['median_low'])} to {pct(s['median_high'])}"
    return [name, str(s["n"]), win, pct(s["median"]), interval, pct(s["mean"])]


HEAD = ["Who", "Signals", "Win rate", "Median", "95% interval", "Mean"]


def _sections(report: dict[str, Any]) -> list[tuple[str, list[list[str]], str]]:
    out = []
    for h, r in report["returns"].items():
        if not r["statuses"]:
            continue
        table = [
            _stats_cells("Buying at the first wallet's time", r["leader"]),
            _stats_cells("Following the alert", r["follower"]),
            _stats_cells("Following, linked wallets", r["linked"]),
            _stats_cells("Following, no link found", r["no_link_found"]),
        ]
        counts = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in r["statuses"].items())
        note = f"{VERDICTS[r['no_link_vs_linked']['verdict']]} Signal status: {counts}."
        out.append((f"Returns after {h}", table, note))
    return out


def _intro(report: dict[str, Any]) -> str:
    groups = ", ".join(f"{report['groups'][k]} with {v}" for k, v in GROUPS.items())
    return (
        f"{report['signals']} signals: {groups}. "
        f"{report['wallets']} wallets trace back to at most {report['actors_at_most']} actors."
    )


def _method(report: dict[str, Any]) -> str:
    s = report["settings"]
    return (
        f"Followers buy {s['delay']} seconds after the alert and pay {s['cost_pct'] * 100:g}% per side. "
        "Tokens that stopped trading count as a total loss. Wallets are linked when they bought 3 or more other tokens within 2 seconds of each other before the signal, or when a private wallet funded both. Linked wallets act together; they may still have different owners. Funding is followed up to "
        f"{s['hops']} steps; busy accounts such as exchanges never link wallets. "
        "No link found does not prove that wallets are independent. Research only, not advice."
    )


def _signal_rows(report: dict[str, Any]) -> list[list[str]]:
    out = []
    for r in report["rows"]:
        ind = r["independence"]
        kinds = sorted({link["kind"].replace("_", " ") for link in ind["links"]})
        returns = ", ".join(
            f"{h} {pct(o['net']) if o['net'] is not None else o['status'].replace('_', ' ')}"
            for h, o in r["follower"].items()
        )
        out.append(
            [
                r["token"],
                f"{ind['wallets']} → {ind['at_most']}",
                ", ".join(kinds) or GROUPS[r["group"]],
                f"{ind['coverage'] * 100:.0f}%",
                returns or "n/a",
            ]
        )
    return out


SIGNAL_HEAD = [
    "Token",
    "Wallets → actors (at most)",
    "Evidence",
    "Wallets checked",
    "Follower return",
]


def to_markdown(report: dict[str, Any]) -> str:
    def table(head: list[str], rows: list[list[str]]) -> str:
        lines = [head, ["---"] * len(head), *rows]
        return "\n".join(
            "| " + " | ".join(c.replace("|", "/") for c in line) + " |" for line in lines
        )

    parts = ["# Signal audit", _intro(report)]
    for title, rows, note in _sections(report):
        parts += [f"## {title}", table(HEAD, rows), note]
    parts += ["## Signals", table(SIGNAL_HEAD, _signal_rows(report)), _method(report)]
    return "\n\n".join(parts) + "\n"


STYLE = """body{font:16px/1.5 system-ui,sans-serif;color:#17211d;background:#fbfaf6;max-width:1080px;margin:40px auto;padding:0 20px}
h1{font-size:34px;margin:0 0 8px}h2{font-size:22px;margin:36px 0 10px}.lead{font-size:19px}
.w{overflow-x:auto}table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:9px 14px 9px 0;border-bottom:1px solid #d8dbd3;white-space:nowrap}
th{color:#5d6a64;font-weight:600}td{font-variant-numeric:tabular-nums}.m{color:#5d6a64}"""


def to_html(report: dict[str, Any]) -> str:
    def table(head: list[str], rows: list[list[str]]) -> str:
        top = "".join(f"<th>{escape(c)}</th>" for c in head)
        body = "".join("<tr>" + "".join(f"<td>{escape(c)}</td>" for c in r) + "</tr>" for r in rows)
        return f'<div class="w"><table><tr>{top}</tr>{body}</table></div>'

    parts = [f'<h1>Signal audit</h1><p class="lead">{escape(_intro(report))}</p>']
    for title, rows, note in _sections(report):
        parts.append(f"<h2>{escape(title)}</h2>{table(HEAD, rows)}<p>{escape(note)}</p>")
    parts.append(f"<h2>Signals</h2>{table(SIGNAL_HEAD, _signal_rows(report))}")
    parts.append(f'<p class="m">{escape(_method(report))}</p>')
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>Signal audit</title><style>{STYLE}</style></head><body>{''.join(parts)}</body></html>"
    )
