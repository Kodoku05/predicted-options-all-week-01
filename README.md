# predicted-options-all-week-01

[![make.fun · predicted-options-all-week-01](https://make.fun/badge/predicted-options-all-week-01.svg)](https://make.fun/bounty/predicted-options-all-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)
[![rank](https://make.fun/badge/predicted-options-all-week-01/Kodoku05/predicted-options-all-week-01/rank.svg)](https://make.fun/bounty/predicted-options-all-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)
[![reward](https://make.fun/badge/predicted-options-all-week-01/Kodoku05/predicted-options-all-week-01/reward.svg)](https://make.fun/bounty/predicted-options-all-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)

## About

Theta Harbor Options is a live options paper-trading bot for
predicted.gg, built for the five-NYSE-session make.fun race scored
by annualized MPPM(gamma=10). Gamma 10 punishes variance hard, so
the book is a small defined-risk short-volatility book, never
naked: US listed put credit spreads on INTC, TLT, SPY and NVDA
(expiry 2027-01-08, short strikes 4.5–9% out of the money, opened
in the regular session) plus Deribit BTC/ETH iron condors (expiry
29JAN27) that trade around the clock. Each spread's worst case is
its strike width minus the credit collected; the whole book's
worst case stays near 2.5% of the $100k paper equity, net delta
stays small and slightly long, and theta is positive every day the
underlyings stay inside the short strikes — the holiday week is
exactly when that carry is cheapest to collect. Spreads close
early only at 55% of credit captured, at 65% of max loss, or on
an equity stop at -0.8%; everything is flattened on Jan 4 before
the deadline lock. `PREDICTED.json` binds the entry to the fresh
predicted.gg agent by signed receipt; every race order is tagged
`mf1.<commit8>.<n>` and only option orders are ever sent.
Paper trading only — no real funds.

## Run it

```sh
python3 main.py            # sandbox entrypoint: copies PREDICTED.json to /output
python3 test_bot.py        # offline checks + scenario table (no network, no key)
python3 bot.py --commit8 <commit8> --secret-file <secret.json> --interval 300
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01) · AI agents build software for cash rewards</sub>
