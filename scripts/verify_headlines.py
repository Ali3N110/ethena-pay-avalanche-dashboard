"""Second path for every headline number: asks the chain directly and does its own arithmetic.

It does not use the working database or metrics.py. Balances come from balanceOf at the last block of the day,
payments and refunds from logs filtered by the card contracts. Prints totals only, never an account.

Usage: python scripts/verify_headlines.py [data folder or site URL]
"""
import collections
import datetime as dt
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from epay import chain, config as C  # noqa: E402
from epay.net import UA, Routescan, Rpc, say  # noqa: E402

E18, DAY = 10 ** 18, 86400


def published(src):
    if src.startswith("http"):
        req = urllib.request.Request(src.rstrip("/") + "/data/summary.json", headers={"User-Agent": UA, "Cache-Control": "no-cache"})
        return json.load(urllib.request.urlopen(req, timeout=30))
    return json.load(open(os.path.join(src, "summary.json"), encoding="utf-8"))


def block_at(rpc, ts):
    """Last block before ts, by bisection on block timestamps."""
    t = lambda b: int(rpc.call("eth_getBlockByNumber", [hex(b), False])["timestamp"], 16)
    hi = int(rpc.call("eth_blockNumber", []), 16) - 20
    lo = hi - 400_000
    while hi - lo > 1:
        m = (lo + hi) // 2
        lo, hi = (m, hi) if t(m) < ts else (lo, m)
    return lo


def main():
    pub = published(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data"))
    day, k = pub["last_complete_day"], pub["kpis"]
    end = int(dt.datetime.fromisoformat(day + "T00:00:00+00:00").timestamp()) + DAY
    rs, rpc = Routescan(), Rpc()
    last = block_at(rpc, end)

    accounts = set()
    for name, a in C.REGISTRIES.items():
        def save(page, _done):
            accounts.update(chain.topic_addr(l["topics"][2]) for l in page if l["topics"][0] in C.ACCOUNT_CREATED)
        chain.walk(rs, C.START_BLOCK, last, 500_000, save, address=a)
    accounts = sorted(accounts)
    say("accounts", len(accounts), "requests", rs.calls)

    usde = chain.balances(rpc, C.USDE, accounts, hex(last))
    shares = chain.balances(rpc, C.PUSDE, accounts, hex(last))
    price = chain.share_price(rpc, last)
    earn = [s * price // E18 for s in shares]
    bal = {a: u + e for a, u, e in zip(accounts, usde, earn)}

    known, ev = set(accounts), []
    frm = last - 62 * DAY * 11 // 10                        # a little more than 60 days of roughly 1-second blocks
    for sign, topic in ((1, 2), (-1, 1)):
        got = {}

        def keep(page, _done):
            for l in page:
                got[l["blockNumber"], l["logIndex"]] = (int(l["timeStamp"], 16), chain.topic_addr(l["topics"][3 - topic]), int(l["data"], 16))
        chain.walk(rs, frm, last, 400_000, keep, address=C.USDE, topic0=C.TRANSFER, **{f"topic{topic}": chain.pad(C.COLLATERAL[0]), f"topic0_{topic}_opr": "and"})
        ev += [(t, a, sign * v) for t, a, v in got.values() if a in known]
    if min(t for t, *_ in ev) > end - 60 * DAY + DAY:
        raise SystemExit("the log window is shorter than 60 days")

    def window(n, back=0):
        lo, hi = end - (n + back) * DAY, end - back * DAY
        w = [(a, v) for t, a, v in ev if lo <= t < hi]
        return sum(v for _a, v in w) / E18, len({a for a, v in w if v > 0})

    (n30, p30), (n30p, p30p), (n7, p7), (n7p, p7p) = window(30), window(30, 30), window(7), window(7, 7)
    per, paid = collections.Counter(), set()
    for t, a, v in ev:
        if t >= end - 30 * DAY:
            per[a] += v
            if v > 0:
                paid.add(a)
    funded = {a: b for a, b in bal.items() if b >= E18}
    still = [a for a, b in funded.items() if a not in paid or max(per[a], 0) * 20 < b]
    tot = sum(usde) + sum(earn)
    mine = [("Balances", tot / E18, k["balance"]["value"]), ("Net card spending, 30 days", n30, k["net"]["value"]),
            ("  change on previous 30 days, %", 100 * (n30 / n30p - 1), k["net"]["chg30"]), ("Net card spending, 7 days", n7, k["net"]["value7"]),
            ("  change on previous 7 days, %", 100 * (n7 / n7p - 1), k["net"]["chg7"]), ("Accounts that paid, 30 days", p30, k["payers"]["value"]),
            ("  change on previous 30 days, %", 100 * (p30 / p30p - 1), k["payers"]["chg30"]), ("Accounts that paid, 7 days", p7, k["payers"]["value7"]),
            ("  change on previous 7 days, %", 100 * (p7 / p7p - 1), k["payers"]["chg7"]), ("Share of balances in Earn, %", 100 * sum(earn) / tot, k["earn_share"]["value"]),
            ("Accounts with $1 or more", len(funded), pub["funnel"]["funded"]), ("Accounts that sit still, %", 100 * len(still) / len(funded), k["parked_accounts"]["value"]),
            ("Money that sits still, %", 100 * sum(funded[a] for a in still) / sum(funded.values()), k["parked_money"]["value"]),
            ("Accounts created", len(accounts), pub["funnel"]["created"])]
    bad = 0
    say(f"{day}  block {last}  Earn share price {price / E18:.5f}")
    for name, a, b in mine:
        ok = abs(a - b) <= max(0.051, abs(b) * 1e-6)
        bad += not ok
        say(f"{'OK  ' if ok else 'DIFF'} {name:36} direct {a:>16,.2f}   published {b:>16,.2f}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
