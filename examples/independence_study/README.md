# Do clustered buys come from separate actors?

A small check on public data, taken on 23 December 2026. It is a pilot, not a market-wide result.

**Sample.** 23,841 recent buys of 189 trending, new and top Solana tokens. The stand-in watchlist is the 1,023 wallets that bought at least two of them. 100 clusters of three or more of those wallets, one per token.

**Funding source: not measurable this way.** 335 of the 350 wallets have more than 1,000 transactions, so walking back to their first one over the public RPC was cut short. No cluster shrank, but only 1% of wallets were resolved. This says nothing about independence.

**Buying in step: measurable, and well above chance.** Clusters containing wallets that had bought 3+ other tokens within seconds of each other:

| Evidence used | Window | Clusters | By chance |
| --- | --- | --- | --- |
| Only trades before the signal | 10 s | 16 / 100 | 1.2 |
| Only trades before the signal | 2 s | 11 / 100 | 0.1 |
| All trades in the sample | 10 s | 43 / 100 | 5.0 |
| All trades in the sample | 2 s | 33 / 100 | 0.4 |

"By chance" shifts each wallet's trades by a random 1 to 10 minutes, 20 times.

**Following did not pay in this sample.** Buying 60 seconds after the signal, with 2% cost per side:

| Who | Held for | Signals | Win rate | Median return (95% interval) |
| --- | --- | --- | --- | --- |
| First wallet | 15 min | 99 | 10% | -4.1% (-4.9% to -3.7%) |
| Follower | 15 min | 89 | 12% | -4.1% (-4.7% to -3.6%) |
| First wallet | 1 h | 99 | 19% | -4.5% (-5.7% to -3.7%) |
| Follower | 1 h | 89 | 22% | -5.2% (-6.6% to -3.8%) |

Most of the median loss is the assumed 4% round-trip cost. The first wallet did no better than the follower. Eleven signals had no price soon after the alert and are left out. With 11 linked and 24 unlinked signals, the two groups cannot be compared yet. A first run showed one candle 3,500 times above its neighbours, so single-candle spikes are now dropped.

**Limits.** We looked at buying in step after seeing the funding result. It does not prove common ownership: separate bots can react to the same trigger. The median token has 17 minutes of history, one day was sampled, and the wallets are active traders rather than a real user's watchlist.

```bash
python collect.py buys.json
python analyze.py buys.json study.json
python chance_check.py buys.json study.json
python returns.py buys.json study.json returns.json
```
