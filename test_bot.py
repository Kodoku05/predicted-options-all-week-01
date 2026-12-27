#!/usr/bin/env python3
"""Offline checks for Theta Harbor Options (no network, no key).

Covers OCC symbol formation, strike snapping, Black-Scholes sanity,
MPPM(gamma=10) math, NYSE session windows, worst-case book size,
and a scenario table (calm / rally / selloff / crash) priced with
Black-Scholes so the risk shape is verified before any live order.
"""
import math
from datetime import datetime, timezone

import bot


def check(name, cond):
    print(("PASS" if cond else "FAIL"), name)
    assert cond, name


check("occ intc put", bot.occ_symbol("INTC", "2027-01-08", "put", 53)
      == "INTC270108P00053000")
check("occ spy call", bot.occ_symbol("SPY", "2027-01-08", "call", 785)
      == "SPY270108C00785000")
check("snap down", bot.snap_down(44180, 1000) == 44000)
check("snap up", bot.snap_up(57734, 1000) == 58000)
check("bs put intrinsic floor",
      bot.bs_price(50, 53, 0.0, 0.45, "put") == 3.0)
atm_put = bot.bs_price(57, 57, 11 / 365, 0.45, "put")
check("bs atm put sane", 1.2 < atm_put < 1.9)
otm_put = bot.bs_price(57, 53, 11 / 365, 0.45, "put")
check("bs otm put < atm", 0 < otm_put < atm_put)
check("mppm flat is 0", abs(bot.mppm_gamma10([0.0] * 5)) < 1e-12)
check("mppm steady gain positive",
      bot.mppm_gamma10([0.0002] * 5) > 0.04)
check("mppm variance punished",
      bot.mppm_gamma10([0.01, -0.01, 0.01, -0.01, 0.0]) < -0.1)
check("session mon open",
      bot.in_nyse_session(datetime(2026, 12, 28, 15, 0,
                                   tzinfo=timezone.utc)))
check("session sunday closed",
      not bot.in_nyse_session(datetime(2026, 12, 27, 15, 0,
                                       tzinfo=timezone.utc)))
check("session jan1 closed",
      not bot.in_nyse_session(datetime(2027, 1, 1, 15, 0,
                                       tzinfo=timezone.utc)))
check("session after close",
      not bot.in_nyse_session(datetime(2027, 1, 4, 21, 5,
                                       tzinfo=timezone.utc)))

# Worst case if every put spread goes to max loss at once (the two
# condors can only lose on one side each): must stay near 2.5% of
# the $100k equity, before credits.
worst = sum(width * 100 * contracts
            for _, _, contracts, _, width, _ in bot.US_SPREADS)
worst += sum(width * qty
             for _, _, qty, _, _, width, _ in bot.DERIBIT_CONDORS)
print(f"worst-case width sum before credits: ${worst:.0f}")
check("worst case <= 3% equity", worst <= 3000)

# Scenario table: US put spreads marked with Black-Scholes at entry
# (11d to expiry) vs Jan 4 close (4d left), spot shocked by x.
SPOTS = {"INTC": 57.07, "TLT": 79.67, "SPY": 740.23, "NVDA": 141.83}
for shock in (0.0, 0.02, -0.02, -0.05):
    pnl = 0.0
    for _, und, contracts, otm, width, iv in bot.US_SPREADS:
        spot = SPOTS[und]
        short_k = spot * (1 - otm)
        long_k = short_k - width
        credit = (bot.bs_price(spot, short_k, 11 / 365, iv, "put")
                  - bot.bs_price(spot, long_k, 11 / 365, iv, "put"))
        shocked = spot * (1 + shock)
        iv2 = iv * (1.25 if shock < 0 else 0.9)
        cost = (bot.bs_price(shocked, short_k, 4 / 365, iv2, "put")
                - bot.bs_price(shocked, long_k, 4 / 365, iv2, "put"))
        pnl += (credit - cost) * 100 * contracts
    print(f"US spreads shock {shock:+.0%}: model pnl ${pnl:+.0f} "
          f"({pnl / 1000:+.3f}% equity)")
print("all offline checks passed")
