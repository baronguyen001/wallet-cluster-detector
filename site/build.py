"""Turn measured days into site/data.js. Usage: PYTHONPATH=src python site/build.py <measurement folder> <day> [<day> ...]

Each day folder holds buys.json, study.json, funding.json and returns.json from examples/independence_study.
"""

import json
import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path

from clusterdetect.audit.independence import co_trading_links

WINDOW, MIN_TOKENS, BUSY = 2, 3, 5000


def load(day: Path, name: str):
    return json.loads((day / name).read_text(encoding="utf-8"))


def groups_of(wallets, pairs):
    parent = {w: w for w in wallets}

    def root(w):
        while parent[w] != w:
            w = parent[w]
        return w

    for a, b in pairs:
        parent[root(a)] = root(b)
    out = defaultdict(list)
    for w in wallets:
        out[root(w)].append(w)
    return list(out.values())


def build_day(day: Path) -> list[dict]:
    buys, funding = load(day, "buys.json"), load(day, "funding.json")
    names = {b["token_mint"]: b["name"].split(" / ")[0] for b in buys}
    by_wallet = defaultdict(list)
    for b in buys:
        if b["side"] == "buy":
            by_wallet[b["wallet"]].append(b)
    returns = {
        (r["token"], r["timestamp"]): r["follower"] for r in load(day, "returns.json")["rows"]
    }
    funded, funder_tx = funding["wallets"], funding["funder_tx"]
    out = []
    for c in load(day, "study.json"):
        ws, ts = c["wallets"], c["ts"]
        history = [b for w in ws for b in by_wallet[w]]
        # Same rule as the audit: a link needs evidence from before the first of these wallets bought.
        start = min(b["timestamp"] for b in history if b["token_mint"] == c["token"])
        first = defaultdict(dict)
        for b in history:
            t = b["token_mint"]
            if t != c["token"] and b["timestamp"] < start:
                first[b["wallet"]][t] = min(
                    b["timestamp"], first[b["wallet"]].get(t, b["timestamp"])
                )
        links = []
        for link in co_trading_links(
            ws,
            history,
            exclude_token=c["token"],
            before_ts=start,
            window_seconds=WINDOW,
            min_tokens=MIN_TOKENS,
        ):
            a, b = first[link.a], first[link.b]
            both = [(t, a[t], abs(a[t] - b[t])) for t in a.keys() & b.keys()]
            same = sorted((x for x in both if x[2] <= WINDOW), key=lambda x: x[1])
            links.append(
                {
                    "a": ws.index(link.a),
                    "b": ws.index(link.b),
                    "kind": "step",
                    "tokens": [[names[t], when, gap] for t, when, gap in same],
                }
            )
        for a, b in combinations(ws, 2):
            fa, fb = funded.get(a, {}), funded.get(b, {})
            ga, gb = fa.get("funder"), fb.get("funder")
            # The first deposit must be older than the signal, as with trades.
            if (
                ga
                and ga == gb
                and (funder_tx.get(ga) or BUSY) < BUSY
                and max(fa["ts"], fb["ts"]) < start
            ):
                links.append(
                    {
                        "a": ws.index(a),
                        "b": ws.index(b),
                        "kind": "funder",
                        "funder": ga,
                        "sol": [round(x["lamports"] / 1e9, 3) for x in (fa, fb)],
                        "at": [fa["ts"], fb["ts"]],
                    }
                )
            for child, parent, f in ((a, b, fa), (b, a, fb)):
                if f.get("funder") == parent and f["ts"] < start:
                    links.append(
                        {
                            "a": ws.index(a),
                            "b": ws.index(b),
                            "kind": "direct",
                            "from": parent,
                            "to": child,
                            "sol": [round(f["lamports"] / 1e9, 3)],
                            "at": [f["ts"]],
                        }
                    )

        checked = set()
        for w in ws:
            f = funded.get(w, {}).get("funder")
            if len(first[w]) >= MIN_TOKENS or (f and (funder_tx.get(f) or BUSY) < BUSY):
                checked.add(w)
        linked = {ws[i] for link in links for i in (link["a"], link["b"])}
        hour = returns.get((c["token"], ts), {}).get("1h", {})
        out.append(
            {
                "day": day.name,
                "token": c["token"],
                "name": names.get(c["token"], c["token"][:6]),
                "ts": ts,
                "wallets": ws,
                "links": links,
                "groups": len(groups_of(ws, [(ws[x["a"]], ws[x["b"]]) for x in links])),
                "unchecked": [i for i, w in enumerate(ws) if w not in linked and w not in checked],
                "net1h": round(hour["net"], 4) if hour.get("status") == "ok" else None,
            }
        )
    return out


def main() -> None:
    root = Path(sys.argv[1])
    signals, days = [], []
    for name in sys.argv[2:]:
        rows = build_day(root / name)
        follower = load(root / name, "returns.json")["returns"]["1h"]["follower"]
        days.append(
            {
                "day": name,
                "signals": len(rows),
                "linked": sum(bool(r["links"]) for r in rows),
                "n": follower["n"],
                "win": follower["win_rate"],
                "median": follower["median"],
            }
        )
        signals += rows
    data = json.dumps({"days": days, "signals": signals}, ensure_ascii=False, separators=(",", ":"))
    script = "window.DATA=" + data.replace("</", "<\\/") + ";\n"
    Path(__file__).with_name("data.js").write_text(script, encoding="utf-8", newline="\n")
    print(days, len(data))


if __name__ == "__main__":
    main()
