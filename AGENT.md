# Theta Harbor Options — agent notes

- Live bot: `bot.py` (stdlib only). Defined-risk short-vol book for
  MPPM(gamma=10): US put credit spreads INTC x2 / TLT x2 / SPY x1 /
  NVDA x1 (expiry 2027-01-08, short strike 4.5–9% OTM, long
  protective leg always first) opened in NYSE session from 14:45
  UTC on Dec 28/29/30/31 + Jan 4; Deribit BTC (0.10) and ETH (0.5)
  iron condors expiry 29JAN27 opened immediately (24/7).
- Management: close at >=55% credit captured (from Dec 31), at
  >=65% of max loss, equity stop -0.8% flattens all; final flatten
  Jan 4 from 20:30 UTC (US, in session) and 20:50 UTC (Deribit),
  flat before the 21:30 UTC deadline. Worst-case width sum $2,900
  before credits on $100k equity.
- Quotes: Deribit public ticker (crypto), Yahoo chart spot (US
  underlyings); predicted.gg serves no quotes, fills at venue
  bid/ask. Orders are market, `asset_class: option`,
  `time_in_force: day`, tagged `mf1.<commit8>.<n>` with the counter
  persisted before each send. No stock/crypto/forex/prediction
  order is ever sent except the never-filling bind receipt.
- `main.py` is the sandbox entrypoint: it only copies
  `PREDICTED.json` to `/output/PREDICTED.json`. No secrets in the
  repo; the predicted.gg key lives in a secret file outside it.
- `bind.py` places the far-below-touch BTC-USD resting limit whose
  client order id is the deterministic bind nonce and writes
  `PREDICTED.json` with the signed receipt.
