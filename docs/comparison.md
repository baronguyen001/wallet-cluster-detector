# Comparison

wallet-cluster-detector is a read-only auditor for existing Solana wallet alerts: whether buyers acted together, and what a follower would have earned after delay and costs. Cielo and Bubblemaps overlap with parts of this workflow; Nansen also provides related-wallet data. This comparison describes public documentation, without testing signed-in features.

**Checked on 2026-12-27.** This date applies to every source and table cell. “Not found in official sources” means unverified in the pages checked, rather than a confirmed absence.

| Criterion | Cielo | Bubblemaps | wallet-cluster-detector | Nansen |
| --- | --- | --- | --- | --- |
| Main purpose | Wallet tracking, alerts and copy trading. [C1] | Holder distribution and wallet-link analysis. [B0] | Audit existing alerts for coordination and follower returns. [W1]. | Wallet intelligence and Smart Money analytics. [N1] |
| Input | Wallets, lists and alert filters. [C2] | Token name/address and chain; additional addresses. [B1] | Alert token, timestamp and wallets; buy history for timing checks. [W1]. | Wallet and chain, or token-specific queries. [N1][N2] |
| Output | Feed, alerts, profiles and PnL. [C1][C3] | Maps, holder clusters and transfer details. [B1] | Audit results, transaction evidence and follower PnL. [W1]. | Related addresses, relationship types, transactions and PnL. [N2][N3] |
| Wallet links | Related Wallets by interaction frequency; Whale adds a map. [C3] | Holder transfer links; Magic Nodes adds intermediaries, including shared gas funders. [B1][B2] | Repeated purchases across 3+ other tokens within seconds, or a shared private funder. [W1]. | Onchain interactions, including funding, with transaction evidence. Current snapshot, without historical look-back. [N2] |
| Coordinated buying | Multi-wallet token alerts. [C2] | Launch bundles: same-block or near-simultaneous buys; official blog also describes cross-token patterns. [B3] | Checks repeated timing before the alert, when buy history is available. [W1]. | Equivalent alert-level timing rule not found in official sources. [N2] |
| Follower PnL after costs | Simulation and Copy Traders PnL, delay and fees/buy; complete two-sided costs for imported alerts unverified. [C3][C4] | Wiki lists P&L for BMT holders. Alert-following replay after delay and costs not found in official sources. [B4] | Hypothetical follower PnL after delay and fees. [W1]. | Wallet PnL and historical backtesting data; packaged follower-alert audit after costs not found in official sources. [N1][N3] |
| Integration | REST API and WebSocket. General SDK/webhook not found in checked official sources. [C5] | REST API, OpenAPI and iframe. SDK/webhook not found in checked official sources. [B5][B6] | CLI, local HTTP and MCP; README also lists Python access and an inbound webhook. [W1]. | API, CLI and MCP. FAQ says no third-party analytics SDK/libraries. Webhook not found in official sources. [N4][N6] |
| Free tier | Web: 250 EVM + 50 Solana wallets. API: 5,000 credits. [C6][C7] | V2 is free; Wiki lists free Magic Nodes and Time Travel. [B4] | Open source. No paid service plan found in README; data costs depend on providers. [W1]. | API: 100 trial credits, then daily top-up to a 10-credit balance. [N5] |
| Paid pricing, USD | Conflicting sources: homepage Pro $65 monthly/$59 annual-billed; Whale $219/$199. Subscribe: $59/$49 and $199/$166. Separate API: $89/$188 monthly. [C0][C6][C7] | Subscription price not readable on official plans page. Pay-per-call: credits × $0.0034, minimum $0.002. BMT feature access listed without a fixed price. [B4][B7][B8] | No paid plan found in README. [W1] | Pro $69 monthly or $49/month billed annually; credits $1/1,000, minimum purchase $10. [N5] |
| Source availability | Core source license not found in official sources; closed-source status unverified. [C0] | Core source license not found in official sources. OpenAPI is an interface specification. [B5] | Open source. [W1]. | Core analytics license not found in official sources. [N4] |
| Chains | Tracking on 23 chains, including Solana; features vary by chain. [C1][C8] | 14 chains, including Solana, Ethereum, Base, BNB Chain, TON and Tron; full list on homepage. [B0] | Solana audit focus. README adds a Base detector adapter; full Base audit support unverified. [W1] | Multi-chain, including Solana; coverage differs between related-wallet and PnL endpoints. [N2][N3] |

## Where this tool is weaker

- Missing buy history prevents timing checks; public RPC funding lookups can leave wallets unchecked. [W1]
- Current-pool price selection can favor surviving tokens. Simulated returns do not establish real execution results. [W1]
- Cielo provides discovery and copy trading in one interface; Bubblemaps provides interactive investigation maps. [C1][B1]
- Coordination is not proof of common ownership. No link found does not establish independence. [W1]

## Using them together

These are proposed workflows, not existing connectors or partnerships. An adapter must preserve alert timestamps and provide pre-alert buys; holder snapshots alone are insufficient.

- **Cielo:** collect alerts and buys through its feed/stream, normalize them, then call the local audit HTTP or MCP interface. Keep the audit beside the original alert. [C5]
- **Bubblemaps:** place a map or iframe beside an audit report; use its API for holder and transfer context. [B5][B6]
- **Nansen:** compare funding relationships and prepare buy history from historical trades. Its current Related Wallets snapshot cannot establish that a link existed before an old alert. [N1][N2]

The useful distinction to test is a reusable audit of imported alerts with pre-alert evidence and follower costs. Cielo already evaluates copiers, and Bubblemaps already covers funding and launch timing; these are not exclusive features. [C4][B2][B3]

Sources below were checked on 2026-12-27. Pricing conflicts remain unresolved without checkout access.

[C0]: https://cielo.finance/
[C1]: https://docs.cielo.finance/
[C2]: https://docs.cielo.finance/wallet-tracking/custom-alerts
[C3]: https://docs.cielo.finance/wallet-tracking/my-wallets/wallet-profiles
[C4]: https://docs.cielo.finance/trading-agents/copy-trading
[C5]: https://docs.cielo.finance/developer-api/getting-started
[C6]: https://docs.cielo.finance/wallet-tracking/subscribe
[C7]: https://docs.cielo.finance/developer-api/credits-and-plans
[C8]: https://docs.cielo.finance/chain-support
[B0]: https://bubblemaps.io/
[B1]: https://wiki.bubblemaps.io/bubblemaps-v2/how-does-it-work
[B2]: https://wiki.bubblemaps.io/bubblemaps-v2/magic-nodes
[B3]: https://blog.bubblemaps.io/whats-the-difference-between-bundle-cluster-2/
[B4]: https://wiki.bubblemaps.io/bubblemaps-v2/premium
[B5]: https://docs.bubblemaps.io/data/api/introduction
[B6]: https://docs.bubblemaps.io/introduction
[B7]: https://pro.bubblemaps.io/api/plans
[B8]: https://docs.bubblemaps.io/data/api/agentic-payments
[N1]: https://docs.nansen.ai/api/overview
[N2]: https://docs.nansen.ai/api/profiler/address-related-wallets
[N3]: https://docs.nansen.ai/api/profiler/address-pnl-and-trade-performance
[N4]: https://nansen.ai/post/best-onchain-data-api-comparison
[N5]: https://docs.nansen.ai/getting-started/credits
[N6]: https://docs.nansen.ai/guides/faq
[W1]: https://github.com/baronguyen001/wallet-cluster-detector/blob/main/README.md
