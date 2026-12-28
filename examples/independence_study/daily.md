# Daily measurements

One row per day, measured by the same code each day. The method is in the [README](README.md). Many tokens and wallets show up on more than one day, so the rows are not independent samples.

- In step: alerts where two or more wallets had bought 3+ other tokens within 2 seconds of each other before the alert.
- Shared funder: alerts where two or more wallets got their first SOL from the same address. Senders with 5,000 or more transactions are ignored.
- By chance: the same count after shifting each wallet's trades by a random 1 to 10 minutes, averaged over 20 runs.
- Followers buy 60 seconds after the alert and pay 2% on each side.

| Day | Buys | Tokens | Wallets | Alerts | In step (by chance) | Shared funder (by chance) | Followers priced | Lost money after 1 h | Median after 1 h (95% interval) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-24 | 24,971 | 216 | 9,159 | 100 | 16 (0.0) | not measured | 96 | 73% | -4.3% (-6.2% to -3.3%) |
| 2026-12-25 | 25,477 | 206 | 8,366 | 100 | 15 (0.0) | 12 (0.9) | 86 | 78% | -3.9% (-4.4% to -3.3%) |
| 2026-12-26 | 26,450 | 218 | 9,538 | 100 | 10 (0.0) | 11 (1.2) | 93 | 82% | -4.3% (-4.6% to -3.8%) |
| 2026-12-27 | 26,387 | 226 | 9,814 | 100 | 3 (0.0) | 7 (0.8) | 92 | 85% | -4.7% (-5.8% to -4.0%) |
| 2026-12-28 | 24,538 | 209 | 8,756 | 100 | 12 (0.0) | 8 (0.8) | 89 | 84% | -4.4% (-5.5% to -4.0%) |
