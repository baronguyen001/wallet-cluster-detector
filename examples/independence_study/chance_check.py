"""Step 3: how often would co-trading links appear by chance?

Each wallet's buys are shifted together by one random offset. That keeps how often and what it
buys, but breaks any real coordination between wallets.
"""

import json
import random
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

from clusterdetect.audit.independence import co_trading_links, estimate

buys = json.loads(Path(sys.argv[1]).read_text())
study = json.loads(Path(sys.argv[2]).read_text())
ROUNDS = int(sys.argv[3]) if len(sys.argv) > 3 else 20
rng = random.Random(7)
by_wallet = defaultdict(list)
for b in buys:
    by_wallet[b["wallet"]].append(b)


def shrunk(offsets, *, only_before, window, tokens):
    count = 0
    for c in study:
        rows = [
            {**b, "timestamp": b["timestamp"] + offsets.get(w, 0)}
            for w in c["wallets"]
            for b in by_wallet[w]
        ]
        links = co_trading_links(
            c["wallets"],
            rows,
            exclude_token=c["token"],
            before_ts=c["ts"] if only_before else None,
            window_seconds=window,
            min_tokens=tokens,
        )
        count += estimate(c["wallets"], {}, extra_links=links).shrinks
    return count


for only_before in (False, True):
    for window, tokens in ((10, 3), (2, 3), (2, 5)):
        args = {"only_before": only_before, "window": window, "tokens": tokens}
        real = shrunk({}, **args)
        fake = [
            shrunk({w: rng.randint(60, 600) * rng.choice((-1, 1)) for w in by_wallet}, **args)
            for _ in range(ROUNDS)
        ]
        when = "evidence before the signal" if only_before else "all evidence"
        print(
            f"{when}, {tokens}+ tokens within {window}s: real {real}/{len(study)}, chance {mean(fake):.1f} (max {max(fake)})"
        )
