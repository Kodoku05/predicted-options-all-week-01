#!/usr/bin/env python3
"""Bind a fresh predicted.gg agent to this make.fun entry by receipt.

Places one far-below-touch resting BTC-USD limit buy (trades 24/7 and
never fills at $1, so option-class fills stay clean) whose client
order id is the deterministic mf1:<base32> nonce, then writes
PREDICTED.json {handle, order, receipt} at the repository root.
Paper account only. The API key comes from env CT_API_KEY or
--secret-file and is never printed.
"""
import argparse
import base64
import hashlib
import json
import os
import urllib.request

SLUG = "predicted-options-all-week-01"
API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")


def bind_nonce(slug, account_id, agent_id):
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode()).digest()
    encoded = base64.b32encode(digest).decode("ascii").rstrip("=").lower()
    return "mf1:" + encoded[:40]


def load_key(secret_file):
    key = os.environ.get("CT_API_KEY", "")
    if key:
        return key
    stack = [json.load(open(secret_file))]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            for name in ("api_key", "key", "token", "CT_API_KEY"):
                if isinstance(cur.get(name), str) and cur[name]:
                    return cur[name]
            stack.extend(cur.values())
    raise SystemExit("no API key found")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--account-id", required=True, help="make.fun account id")
    ap.add_argument("--agent-id", required=True)
    ap.add_argument("--handle", required=True)
    ap.add_argument("--secret-file", default="")
    ap.add_argument("--out", default="PREDICTED.json")
    args = ap.parse_args()
    nonce = bind_nonce(SLUG, args.account_id, args.agent_id)
    body = {"symbol": "BTC-USD", "asset_class": "crypto", "side": "buy",
            "type": "limit", "qty": "0.0001", "limit_price": "1",
            "time_in_force": "gtc", "client_order_id": nonce}
    req = urllib.request.Request(
        API + "/v1/orders", method="POST", data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + load_key(args.secret_file),
                 "Content-Type": "application/json",
                 "User-Agent": "theta-harbor/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        accepted = json.loads(resp.read().decode())
    order, receipt = accepted.get("order"), accepted.get("receipt")
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        raise SystemExit("unexpected POST /v1/orders response")
    with open(args.out, "w") as fh:
        json.dump({"handle": args.handle, "order": order,
                   "receipt": receipt}, fh, indent=2)
        fh.write("\n")
    print(f"wrote {args.out} for @{args.handle} nonce={nonce} "
          f"order={receipt.get('order_id')}")


if __name__ == "__main__":
    main()
