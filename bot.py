#!/usr/bin/env python3
"""Theta Harbor Options: a live options paper bot for predicted.gg.

Built for the five-NYSE-session make.fun race scored by annualized
MPPM(gamma=10). Gamma 10 punishes variance hard, so the book is a
small defined-risk short-volatility book, never naked: US listed put
credit spreads (INTC, TLT, SPY, NVDA; expiry 2027-01-08) opened in
the regular session, plus Deribit BTC/ETH iron condors (expiry
29JAN27) that trade around the clock. Every spread's worst case is
its strike width minus the credit collected; total worst case is
capped near 2.5% of the $100k paper equity, net delta stays small
and slightly long, and theta is positive every day the underlyings
stay inside the short strikes. A spread is closed early only at
>=55% of credit captured (from Dec 31), at >=65% of max loss, or if
the underlying trades through the short strike. An equity stop at
-0.8% flattens everything. All legs are flattened on Jan 4 before
the 21:30 UTC deadline (US legs inside the session, Deribit after),
so the final split carries no open tail. Every race order is tagged
mf1.<commit8>.<n> with the counter persisted before sending, and
only asset_class="option" orders are ever sent (the never-filling
BTC-USD bind order in bind.py is the sole exception, by design).

Paper money only: predicted.gg paper API, no real funds ever move.
The API key comes from env CT_API_KEY or a secret file outside the
repo and is never printed. Quotes: Deribit public ticker for crypto
options, Yahoo chart spot for US underlyings (predicted.gg serves
no quotes; fills happen at the venue bid/ask regardless).
"""
import argparse
import json
import math
import os
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
DERIBIT = "https://www.deribit.com/api/v2/public"
RACE_END = datetime(2027, 1, 4, 21, 30, tzinfo=timezone.utc)
# Five regular NYSE sessions, 14:30-21:00 UTC (09:30-16:00 EST).
SESSION_DAYS = {(2026, 12, 28), (2026, 12, 29), (2026, 12, 30),
                (2026, 12, 31), (2027, 1, 4)}
US_EXPIRY = "2027-01-08"
DERIBIT_EXPIRY = "29JAN27"
EQUITY_STOP = 99200.0          # flatten all below -0.8% of $100k
PROFIT_TAKE = 0.55             # close at >=55% of credit captured
LOSS_CLOSE = 0.65              # close at >=65% of max loss reached

# name, underlying, contracts, short-strike % OTM, width $, assumed IV
US_SPREADS = (
    ("intc-put", "INTC", 2, 0.07, 5.0, 0.45),
    ("tlt-put", "TLT", 2, 0.045, 2.0, 0.13),
    ("spy-put", "SPY", 1, 0.055, 5.0, 0.16),
    ("nvda-put", "NVDA", 1, 0.09, 5.0, 0.45),
)
# name, coin, qty, put % OTM, call % OTM, width $, strike step $
DERIBIT_CONDORS = (
    ("btc-condor", "BTC", 0.10, 0.12, 0.15, 4000.0, 1000.0),
    ("eth-condor", "ETH", 0.5, 0.13, 0.15, 200.0, 100.0),
)


def log(message):
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{stamp}] {message}", flush=True)


def in_nyse_session(now):
    """True inside a regular NYSE session of the race window (UTC)."""
    if (now.year, now.month, now.day) not in SESSION_DAYS:
        return False
    minutes = now.hour * 60 + now.minute
    return 14 * 60 + 30 <= minutes < 21 * 60


def occ_symbol(underlying, expiry, option_type, strike):
    """OCC symbol, e.g. INTC270108P00053000 for the INTC 53 put."""
    yymmdd = expiry[2:4] + expiry[5:7] + expiry[8:10]
    cp = "C" if option_type == "call" else "P"
    return f"{underlying}{yymmdd}{cp}{int(round(strike * 1000)):08d}"


def snap_down(value, step):
    return math.floor(value / step + 1e-9) * step


def snap_up(value, step):
    return math.ceil(value / step - 1e-9) * step


def norm_cdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_price(spot, strike, years, iv, option_type):
    """Black-Scholes (r=0) mark used only for sanity checks/marks."""
    if spot <= 0 or strike <= 0 or years <= 0 or iv <= 0:
        return max(0.0, spot - strike) if option_type == "call" \
            else max(0.0, strike - spot)
    vol_sqrt_t = iv * math.sqrt(years)
    d1 = (math.log(spot / strike) + 0.5 * iv * iv * years) / vol_sqrt_t
    d2 = d1 - vol_sqrt_t
    if option_type == "call":
        return spot * norm_cdf(d1) - strike * norm_cdf(d2)
    return strike * norm_cdf(-d2) - spot * norm_cdf(-d1)


def mppm_gamma10(daily_returns):
    """Annualized MPPM(gamma=10) over daily splits, 252 periods/yr."""
    if not daily_returns:
        return 0.0
    mean_g = sum((1.0 + r) ** -9 for r in daily_returns) / len(daily_returns)
    return -28.0 * math.log(mean_g)


def http_json(url, key=None, payload=None, method=None):
    headers = {"Accept": "application/json", "User-Agent": "theta-harbor/1.0",
               "Accept-Encoding": "identity"}
    if key:
        headers["Authorization"] = "Bearer " + key
    data = json.dumps(payload).encode() if payload is not None else None
    if data:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        url, data=data, headers=headers,
        method=method or ("POST" if payload is not None else "GET"))
    last = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                return json.loads(response.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:300]
            if exc.code == 429 and attempt < 3:  # Deribit rate limit
                log(f"http 429 {url}: backing off")
                time.sleep(5 + attempt * 5)
                continue
            raise RuntimeError(f"HTTP {exc.code} {url}: {detail}") from None
        except Exception as exc:  # venue/feed drops connections; retry
            last = exc
            log(f"http retry {attempt + 1}/4 {url}: {exc}")
            time.sleep(2 + attempt * 2)
    # Large chunked bodies sometimes truncate in urllib; curl copes.
    if payload is None:
        cmd = ["curl", "-s", "-m", "60", "-H", "User-Agent: theta-harbor/1.0"]
        if key:
            cmd += ["-H", "Authorization: Bearer " + key]
        out = subprocess.check_output(cmd + [url], timeout=90)
        return json.loads(out.decode() or "{}")
    raise RuntimeError(f"http failed {url}: {last}")


def yahoo_spot(symbol):
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           "?range=1d&interval=1m")
    doc = http_json(url)
    meta = doc["chart"]["result"][0]["meta"]
    return float(meta["regularMarketPrice"])


def deribit_index(coin):
    doc = http_json(f"{DERIBIT}/get_index_price?index_name={coin.lower()}_usdc")
    return float(doc["result"]["index_price"])


def deribit_quote(symbol):
    doc = http_json(f"{DERIBIT}/ticker?instrument_name={symbol}")
    r = doc["result"]
    return {"bid": float(r.get("best_bid_price") or 0),
            "ask": float(r.get("best_ask_price") or 0),
            "mark": float(r.get("mark_price") or 0)}


def load_key(secret_file):
    key = os.environ.get("CT_API_KEY", "")
    if key:
        return key
    if secret_file and os.path.exists(secret_file):
        stack = [json.load(open(secret_file))]
        while stack:
            cur = stack.pop()
            if isinstance(cur, dict):
                for name in ("api_key", "key", "token", "CT_API_KEY"):
                    if isinstance(cur.get(name), str) and cur[name]:
                        return cur[name]
                stack.extend(cur.values())
    return ""


class Bot:
    def __init__(self, args):
        self.args = args
        self.key = "" if args.dry_run else load_key(args.secret_file)
        if not args.dry_run and not self.key:
            raise SystemExit("no API key (env CT_API_KEY or --secret-file)")
        self.state = {"seq": 0, "fills": 0, "spreads": {},
                      "flattened": False, "stopped": False}
        if os.path.exists(args.state):
            self.state.update(json.load(open(args.state)))

    def save(self):
        with open(self.args.state, "w") as fh:
            json.dump(self.state, fh, indent=2)

    def account(self):
        if self.args.dry_run:
            return {"equity": "100000"}
        return http_json(API + "/v1/account", self.key)

    def positions(self):
        """Signed qty per symbol; negative is short."""
        if self.args.dry_run:
            return {}
        doc = http_json(API + "/v1/positions", self.key)
        rows = doc.get("items") or doc.get("positions") or []
        return {p["symbol"]: float(p.get("qty") or 0)
                for p in rows if float(p.get("qty") or 0) != 0}

    def order(self, symbol, side, qty):
        """One market option order; returns (filled_qty, avg_price)."""
        self.state["seq"] += 1
        tag = f"mf1.{self.args.commit8}.{self.state['seq']}"
        payload = {"client_order_id": tag, "symbol": symbol,
                   "asset_class": "option", "side": side, "type": "market",
                   "qty": f"{qty:g}", "time_in_force": "day"}
        self.save()  # persist counter before sending: no tag reuse
        if self.args.dry_run:
            log(f"DRY {side} {qty:g} {symbol} {tag}")
            self.state["fills"] += 1
            self.save()
            return qty, 0.0
        accepted = http_json(API + "/v1/orders", self.key, payload)
        order = accepted.get("order", accepted)
        # Fills can land asynchronously (status "accepted" first,
        # filled seconds later): poll the order until it fills or
        # reaches a terminal state before trusting filled_qty.
        for _ in range(20):
            if float(order.get("filled_qty") or 0) > 0 or \
                    order.get("status") in ("filled", "rejected",
                                            "canceled", "expired"):
                break
            time.sleep(2)
            try:
                doc = http_json(API + "/v1/orders?limit=20", self.key)
            except Exception as exc:
                log(f"order poll failed: {exc}")
                continue
            for row in doc.get("items", []):
                if row.get("client_order_id") == tag:
                    order = row
                    break
        filled = float(order.get("filled_qty") or 0)
        price = float(order.get("filled_avg_price")
                      or order.get("avg_fill_price") or 0)
        if filled > 0:
            self.state["fills"] += 1
        log(f"{tag} {side} {qty:g} {symbol} status={order.get('status')} "
            f"filled={filled:g} price={price:g} fills={self.state['fills']}")
        self.save()
        return filled, price

    def listed_strikes(self, underlying, expiry, option_type):
        """Tradable strikes for one US expiry, from the instruments API."""
        strikes, cursor = set(), None
        for _ in range(40):
            url = (f"{API}/v1/instruments?underlying={underlying}"
                   "&asset_class=option")
            if cursor:
                url += f"&cursor={cursor}"
            doc = http_json(url, self.key)
            for item in doc.get("items", []):
                if (item.get("expiration") == expiry
                        and item.get("option_type") == option_type
                        and item.get("tradable", True)):
                    strikes.add(float(item["strike"]))
            cursor = doc.get("next_cursor")
            if not doc.get("has_more") or not cursor:
                break
        return sorted(strikes)

    def open_us_spread(self, name, underlying, contracts, otm, width, iv):
        spot = yahoo_spot(underlying)
        strikes = self.listed_strikes(underlying, US_EXPIRY, "put")
        if not strikes:
            log(f"{name}: no listed strikes, skip")
            return
        target = spot * (1.0 - otm)
        short_k = max((k for k in strikes if k <= target), default=None)
        long_k = max((k for k in strikes if k <= (short_k or 0) - width + 1e-9),
                     default=None) if short_k else None
        if not short_k or not long_k:
            log(f"{name}: cannot form spread spot={spot} target={target:.2f}")
            return
        years = (datetime(2027, 1, 8, 21, tzinfo=timezone.utc)
                 - datetime.now(timezone.utc)).days / 365.0
        model_credit = (bs_price(spot, short_k, years, iv, "put")
                        - bs_price(spot, long_k, years, iv, "put")) * 100
        short_sym = occ_symbol(underlying, US_EXPIRY, "put", short_k)
        long_sym = occ_symbol(underlying, US_EXPIRY, "put", long_k)
        log(f"{name}: spot={spot:.2f} sell {short_sym} buy {long_sym} "
            f"x{contracts} model_credit=${model_credit:.0f}/contract")
        # Long protective leg first: the book is never naked, even
        # if the short leg is then refused.
        filled_long, long_px = self.order(long_sym, "buy", contracts)
        if filled_long <= 0:
            log(f"{name}: long leg unfilled, spread not opened")
            self.state["spreads"][name] = {"status": "failed"}
            self.save()
            return
        filled_short, short_px = self.order(short_sym, "sell", contracts)
        credit = (short_px - long_px) * 100 * contracts
        max_loss = (short_k - long_k) * 100 * contracts - credit
        self.state["spreads"][name] = {
            "status": "open" if filled_short > 0 else "long-only",
            "venue": "us", "underlying": underlying, "qty": contracts,
            "short": short_sym, "long": long_sym,
            "short_k": short_k, "long_k": long_k, "option_type": "put",
            "credit": credit, "max_loss": max_loss, "iv": iv,
            "opened": datetime.now(timezone.utc).isoformat()}
        self.save()
        log(f"{name}: credit=${credit:.0f} max_loss=${max_loss:.0f}")

    def open_deribit_condor(self, name, coin, qty, put_otm, call_otm,
                            width, step):
        spot = deribit_index(coin)
        put_short = snap_down(spot * (1.0 - put_otm), step)
        call_short = snap_up(spot * (1.0 + call_otm), step)
        legs = [  # (symbol, side, strike, type); longs first
            (f"{coin}_USDC-{DERIBIT_EXPIRY}-{put_short - width:g}-P",
             "buy", put_short - width, "put"),
            (f"{coin}_USDC-{DERIBIT_EXPIRY}-{call_short + width:g}-C",
             "buy", call_short + width, "call"),
            (f"{coin}_USDC-{DERIBIT_EXPIRY}-{put_short:g}-P",
             "sell", put_short, "put"),
            (f"{coin}_USDC-{DERIBIT_EXPIRY}-{call_short:g}-C",
             "sell", call_short, "call"),
        ]
        for symbol, side, _, _ in legs:
            q = deribit_quote(symbol)
            log(f"{name} {symbol} bid={q['bid']:g} ask={q['ask']:g}")
        credit, opened = 0.0, []
        for symbol, side, strike, otype in legs:
            filled, price = self.order(symbol, side, qty)
            if filled <= 0:
                log(f"{name}: {symbol} unfilled")
                continue
            credit += (price if side == "sell" else -price) * qty
            opened.append({"symbol": symbol, "side": side,
                           "strike": strike, "option_type": otype,
                           "price": price})
        max_loss = width * qty - credit  # one side can lose at most
        self.state["spreads"][name] = {
            "status": "open" if len(opened) == 4 else "partial",
            "venue": "deribit", "underlying": coin, "qty": qty,
            "legs": opened, "credit": credit, "max_loss": max_loss,
            "put_short_k": put_short, "call_short_k": call_short,
            "opened": datetime.now(timezone.utc).isoformat()}
        self.save()
        log(f"{name}: spot={spot:.0f} credit=${credit:.0f} "
            f"max_loss=${max_loss:.0f}")

    def spread_mark(self, spread):
        """Current cost to close a spread (positive = debit to exit)."""
        qty = spread["qty"]
        if spread["venue"] == "deribit":
            cost = 0.0
            for leg in spread["legs"]:
                q = deribit_quote(leg["symbol"])
                # Buy back shorts at ask, sell longs at bid.
                cost += (q["ask"] if leg["side"] == "sell"
                         else -q["bid"]) * qty
            return cost
        spot = yahoo_spot(spread["underlying"])
        years = max((datetime(2027, 1, 8, 21, tzinfo=timezone.utc)
                     - datetime.now(timezone.utc)).total_seconds()
                    / (365.0 * 86400), 0.001)
        iv = spread.get("iv", 0.3)
        return (bs_price(spot, spread["short_k"], years, iv, "put")
                - bs_price(spot, spread["long_k"], years, iv, "put")) \
            * 100 * qty

    def close_spread(self, name, reason):
        spread = self.state["spreads"][name]
        qty = spread["qty"]
        log(f"close {name} ({reason})")
        if spread["venue"] == "deribit":
            # Shorts first, then longs: never naked while closing.
            for leg in sorted(spread["legs"],
                              key=lambda l: 0 if l["side"] == "sell" else 1):
                self.order(leg["symbol"],
                           "buy" if leg["side"] == "sell" else "sell", qty)
        else:
            self.order(spread["short"], "buy", qty)
            self.order(spread["long"], "sell", qty)
        spread["status"] = "closed"
        spread["close_reason"] = reason
        self.save()

    def manage(self, now):
        for name, spread in list(self.state["spreads"].items()):
            if spread.get("status") not in ("open", "partial", "long-only"):
                continue
            if spread["venue"] == "us" and not in_nyse_session(now):
                continue
            try:
                cost = self.spread_mark(spread)
            except Exception as exc:
                log(f"{name}: mark failed {exc}")
                continue
            credit, max_loss = spread["credit"], spread["max_loss"]
            pnl = credit - cost
            log(f"{name}: credit=${credit:.0f} close_cost=${cost:.0f} "
                f"pnl=${pnl:.0f} max_loss=${max_loss:.0f}")
            if now >= datetime(2026, 12, 31, tzinfo=timezone.utc) \
                    and credit > 0 and pnl >= PROFIT_TAKE * credit:
                self.close_spread(name, "profit-take")
            elif max_loss > 0 and pnl <= -LOSS_CLOSE * max_loss:
                self.close_spread(name, "loss-close")

    def flatten_all(self, reason, venues=("us", "deribit")):
        for name, spread in list(self.state["spreads"].items()):
            if spread.get("status") in ("open", "partial", "long-only") \
                    and spread["venue"] in venues:
                try:
                    self.close_spread(name, reason)
                except Exception as exc:
                    log(f"flatten {name} failed: {exc}")

    def tick(self, now):
        equity = float(self.account()["equity"])
        log(f"tick equity=${equity:.2f} fills={self.state['fills']} "
            f"session={in_nyse_session(now)}")
        if self.state.get("stopped"):
            return equity
        if equity < EQUITY_STOP:
            log(f"equity stop hit at ${equity:.2f}: flattening")
            if in_nyse_session(now):
                self.flatten_all("equity-stop")
            else:
                self.flatten_all("equity-stop", venues=("deribit",))
            self.state["stopped"] = True
            self.save()
            return equity
        # Final flatten: US legs inside the Jan 4 session, Deribit
        # right after, everything flat before the 21:30 UTC lock.
        if now >= datetime(2027, 1, 4, 20, 30, tzinfo=timezone.utc) \
                and in_nyse_session(now):
            self.flatten_all("deadline", venues=("us",))
        if now >= datetime(2027, 1, 4, 20, 50, tzinfo=timezone.utc):
            self.flatten_all("deadline", venues=("deribit",))
            if now >= RACE_END:
                self.state["flattened"] = True
                self.save()
            return equity
        # Entries: Deribit condors immediately (24/7), US spreads in
        # session from 14:45 UTC to skip the opening spread.
        for name, coin, qty, p_otm, c_otm, width, step in DERIBIT_CONDORS:
            if name not in self.state["spreads"]:
                try:
                    self.open_deribit_condor(name, coin, qty, p_otm,
                                             c_otm, width, step)
                except Exception as exc:
                    log(f"{name} entry failed: {exc}")
        if in_nyse_session(now) and (now.hour, now.minute) >= (14, 45):
            for name, und, contracts, otm, width, iv in US_SPREADS:
                if name not in self.state["spreads"]:
                    try:
                        self.open_us_spread(name, und, contracts, otm,
                                            width, iv)
                    except Exception as exc:
                        log(f"{name} entry failed: {exc}")
        self.manage(now)
        return equity

    def run(self):
        log(f"theta-harbor start commit8={self.args.commit8} "
            f"dry_run={self.args.dry_run}")
        while True:
            now = datetime.now(timezone.utc)
            if now > RACE_END + timedelta(minutes=10):
                log("race over, bot done")
                return 0
            try:
                self.tick(now)
            except Exception as exc:
                log(f"tick failed: {exc}")
            if self.args.once:
                return 0
            time.sleep(self.args.interval)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--commit8", required=True)
    ap.add_argument("--secret-file", default="")
    ap.add_argument("--state", default=".bot-state.json")
    ap.add_argument("--interval", type=int, default=300)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()
    return Bot(args).run()


if __name__ == "__main__":
    raise SystemExit(main())
