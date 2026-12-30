"""Turns transfers into published aggregates. Pure functions: no network, no files.

Amounts are integers in 1e18 units until the last step. Every published group has at least MIN_GROUP accounts;
smaller ones are merged or left empty (None)."""
import datetime as dt
from collections import Counter, defaultdict, deque

from . import config as C

E18 = 10 ** 18
DAY = 86400
K = C.MIN_GROUP


def day(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%d")


def ts_of(d):
    if len(d) == 10:
        d += "T00:00:00Z"
    return int(dt.datetime.strptime(d, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp())


def add_days(d, n):
    return day(ts_of(d) + n * DAY)


def day_range(a, b):
    out = []
    while a <= b:
        out.append(a)
        a = add_days(a, 1)
    return out


def r2(x):
    return None if x is None else round(x, 2)


def pct(a, b, nd=2):
    return round(100.0 * a / b, nd) if b else None


def split(xfers, accounts, coll):
    """Card payments (account to card contract) and refunds (card contract to account): lists of (ts, account, amount)."""
    pay, ref = [], []
    for ts, _b, _l, tok, f, t, v in xfers:
        if tok == 0:
            if t in coll and f in accounts:
                pay.append((ts, f, v))
            elif f in coll and t in accounts:
                ref.append((ts, t, v))
    return pay, ref


def bucket(net, bal):
    """Which spending group a funded account is in. net and bal are in the same unit."""
    if net is None:
        return "none"
    if net < bal * C.PARKED_BELOW:
        return "lt5"
    if net < bal * 0.25:
        return "b5_25"
    return "b25_100" if net <= bal else "gt100"


def top_share(vals, n, tot):
    return pct(sum(vals[:n]), tot) if tot and len(vals) >= n >= K else None


def daily(xfers, accounts, coll, prices, last_day):
    """Replays every transfer and records the state at each UTC midnight."""
    pay, ref = split(xfers, accounts, coll)
    flow = defaultdict(lambda: defaultdict(lambda: [0, 0]))        # day -> account -> [net, payments]
    for ts, a, v in pay:
        c = flow[day(ts)][a]
        c[0] += v
        c[1] += 1
    for ts, a, v in ref:
        flow[day(ts)][a][0] -= v
    if not xfers:
        raise ValueError("no transfers")
    first = min(day(xfers[0][0]), C.SERIES_START)
    U, E, negatives, received, ever = defaultdict(int), defaultdict(int), 0, set(), set()
    win, roll, cnt = deque(), defaultdict(int), Counter()
    rows, i, n, snap = [], 0, len(xfers), None
    for d in day_range(first, last_day):
        end = ts_of(d) + DAY
        while i < n and xfers[i][0] < end:
            _ts, _b, _l, tok, f, t, v = xfers[i]
            B = U if tok == 0 else E
            if f in accounts:
                B[f] -= v
                negatives += B[f] < 0
            if t in accounts:
                B[t] += v
                if v and f != t:
                    received.add(t)
            i += 1
        today = flow.get(d, {})
        win.append(today)
        for a, (net, k) in today.items():
            roll[a] += net
            if k:                                            # a refund alone does not make an account a payer
                cnt[a] += k
        if len(win) > 30:
            for a, (net, k) in win.popleft().items():
                roll[a] -= net
                cnt[a] -= k
                if not cnt[a]:
                    cnt.pop(a)
        payers = {a for a, (_n, k) in today.items() if k}
        ever |= payers
        if d < C.SERIES_START:
            continue
        shares = sum(E.values())
        if shares and d not in prices:
            raise ValueError(f"no Earn share price for {d}")
        p = prices.get(d, E18)
        bal = {a: v for a, v in U.items() if v}
        for a, s in E.items():
            if s:
                bal[a] = bal.get(a, 0) + s * p // E18
        usde, earn = sum(U.values()), sum(s * p // E18 for s in E.values())
        funded = {a: v for a, v in bal.items() if v >= E18}
        groups = {b: [0, 0] for b, _ in C.BUCKETS}
        for a, v in funded.items():
            g = groups[bucket(max(roll[a], 0) if cnt.get(a) else None, v)]
            g[0] += 1
            g[1] += v
        spend = sorted((max(roll[a], 0) for a in cnt), reverse=True)
        fb, tot = sorted(funded.values(), reverse=True), usde + earn
        shown = len(funded) >= K and len(payers) >= K
        gshown = bool(funded) and all(c == 0 or c >= K for c, _ in groups.values())
        fsum = sum(fb)
        rows.append({
            "date": d, "usde": usde / E18 if shown else None, "earn": earn / E18 if shown else None,
            "balance": tot / E18 if shown else None, "funded": len(funded) if shown else None,
            "payers": len(payers) if shown else None, "payments": sum(k for _n, k in today.values()) if shown else None,
            "net": sum(x for x, _k in today.values()) / E18 if shown else None,
            "payers30": len(cnt) if len(cnt) >= K else None,
            "groups": {b: (c, v / fsum if fsum else 0) for b, (c, v) in groups.items()} if gshown else None,
            "bal_top10": top_share(fb, 10, fsum) if len(fb) >= 200 else None,
            "bal_top100": top_share(fb, 100, fsum) if len(fb) >= 200 else None,
            "bal_top1pct": top_share(fb, len(fb) // 100, fsum),
            "spend_top10": top_share(spend, 10, sum(spend)) if len(spend) >= 200 else None,
            "spend_top100": top_share(spend, 100, sum(spend)) if len(spend) >= 200 else None,
            "spend_top1pct": top_share(spend, len(spend) // 100, sum(spend))})
        if d == last_day:
            snap = dict(funded=funded, fsum=fsum, paid30=set(cnt), ever=set(ever), received=set(received),
                        dust=tot - fsum)
    return {"rows": rows, "negatives": negatives, "snap": snap, "U": dict(U), "E": dict(E)}


def add_ratio(rows):
    """30-day net spending divided by the average daily balance of the same 30 days. Empty until 30 full days exist."""
    for i, r in enumerate(rows):
        w = rows[i - 29:i + 1] if i >= 29 else []
        ok = w and all(x["net"] is not None and x["balance"] is not None for x in w)
        r["net30"] = sum(x["net"] for x in w) if ok else None
        r["ratio"] = 100 * r["net30"] / (sum(x["balance"] for x in w) / 30) if ok else None
        s = rows[i - 6:i + 1] if i >= 6 else []
        r["net7avg"] = sum(x["net"] for x in s) / 7 if s and all(x["net"] is not None for x in s) else None
    return rows


def monthly(pay, ref, settle, last_day):
    """Months with fewer than MIN_GROUP paying or refunded accounts are merged with the next month."""
    m = defaultdict(lambda: dict(gross=0, n=0, ref=0, payers=set(), refunded=set(), settled=0))
    for ts, a, v in pay:
        x = m[day(ts)[:7]]
        x["gross"] += v
        x["n"] += 1
        x["payers"].add(a)
    for ts, a, v in ref:
        x = m[day(ts)[:7]]
        x["ref"] += v
        x["refunded"].add(a)
    for ts, usde, usdc in settle:
        m[day(ts)[:7]]["settled"] += usde + usdc * 10 ** 12
    out, acc = [], None
    for k in sorted(m):
        x = m[k]
        if acc is None:
            acc = dict(x, first=k, last=k)
        else:
            for f in ("gross", "n", "ref", "settled"):
                acc[f] += x[f]
            acc["payers"], acc["refunded"], acc["last"] = acc["payers"] | x["payers"], acc["refunded"] | x["refunded"], k
        if len(acc["payers"]) >= K and (not acc["refunded"] or len(acc["refunded"]) >= K):
            out.append(acc)
            acc = None
    if acc is not None and out:                               # a small current month joins the month before it
        p = out[-1]
        for f in ("gross", "n", "ref", "settled"):
            p[f] += acc[f]
        p["payers"], p["refunded"], p["last"] = p["payers"] | acc["payers"], p["refunded"] | acc["refunded"], acc["last"]
    full = add_days(last_day, 1)[:7]
    return [{"month": x["first"], "month_end": x["last"], "partial": x["last"] >= full, "payments": x["n"],
             "gross": r2(x["gross"] / E18), "refunds": r2(x["ref"] / E18), "net": r2((x["gross"] - x["ref"]) / E18),
             "payers": len(x["payers"]), "settled": r2(x["settled"] / E18)} for x in out]


def _share(c, n):
    """Share in percent, or None when the group or the rest of the cohort is smaller than MIN_GROUP."""
    return pct(c, n, 1) if n >= K and c >= K and (n - c >= K or n == c) else None


def cohorts(pay, last_day):
    """Calendar-month cohorts by first card payment. Everything before September 2026 is one cohort (the test period)."""
    first, days = {}, defaultdict(lambda: defaultdict(set))
    for ts, a, _v in pay:
        first[a] = min(ts, first.get(a, ts))
        d = day(ts)
        days[a][d[:7]].add(d)
    if not first:
        return []
    label = lambda t: max(day(t)[:7], "2026-08")
    groups = defaultdict(list)
    for a, t in first.items():
        groups[label(t)].append(a)
    end, full, months = last_day[:7], add_days(last_day, 1)[:7], []
    x = "2026-08"
    while x <= end:
        months.append(x)
        x = add_days(x + "-28", 5)[:7]
    out = []
    for g in sorted(groups):
        A = groups[g]
        if len(A) < K:
            continue
        cells = []
        for mth in months:
            if mth < g or mth == "2026-08":
                continue
            cells.append({"month": mth, "partial": mth >= full,
                          "any": _share(sum(1 for a in A if days[a].get(mth)), len(A)),
                          "days5": _share(sum(1 for a in A if len(days[a].get(mth, ())) >= 5), len(A))})
        out.append({"cohort": g, "label": "Before Sep" if g == "2026-08" else g, "size": len(A),
                    "partial": g >= full, "cells": cells})
    return out


def promo_of(ts):
    for p in C.PROMOS:
        if ts_of(p["start"]) <= ts < ts_of(p["end"]):
            return p
    return None


def curves(pay, last_day):
    """Share of accounts that paid again in each full week after their first payment, at equal age for every group.

    A week is shown only when every account in the group has completed it. Accounts whose first payment falls in an
    official promotion window form their own group; everyone else is grouped by month."""
    end = ts_of(last_day) + DAY
    first, times = {}, defaultdict(list)
    for ts, a, _v in pay:
        first[a] = min(ts, first.get(a, ts))
        times[a].append(ts)
    g = defaultdict(list)
    for a, t in first.items():
        p = promo_of(t)
        if p:
            g[p["start"], p["name"], p["id"]].append(a)
        elif day(t) >= "2026-09-01":
            g[day(t)[:7], day(t)[:7], "month"].append(a)
    out = []
    for (_k, name, kind), A in sorted(g.items()):
        lastfirst = max(first[a] for a in A)
        if kind == "month" and add_days(name + "-28", 5)[:7] > add_days(last_day, 1)[:7]:
            continue                                         # month still open
        if kind != "month" and end < ts_of(next(p["end"] for p in C.PROMOS if p["id"] == kind)):
            continue                                         # promotion still open
        pts, k = [], 1
        while lastfirst + 7 * DAY * (k + 1) <= end:
            c = sum(1 for a in A if any(first[a] + 7 * DAY * k <= t < first[a] + 7 * DAY * (k + 1) for t in times[a]))
            pts.append(_share(c, len(A)))
            k += 1
        if len(A) >= K and pts:
            out.append({"group": name, "kind": kind, "size": len(A), "weeks": pts})
    return out


def frequency(pay, last_day):
    """How often accounts pay in a calendar month. Months with any group under MIN_GROUP are left out."""
    n, d = defaultdict(Counter), defaultdict(lambda: defaultdict(set))
    for ts, a, _v in pay:
        m = day(ts)[:7]
        n[m][a] += 1
        d[m][a].add(day(ts))
    full, out = add_days(last_day, 1)[:7], []
    for m in sorted(n):
        c, N = n[m].values(), len(n[m])
        b = [sum(1 for x in c if x == 1), sum(1 for x in c if 2 <= x <= 4), sum(1 for x in c if 5 <= x <= 19), sum(1 for x in c if x >= 20)]
        f = sum(1 for x in d[m].values() if len(x) >= 5)
        if min(b) < K or f < K or N - f < K:
            continue
        out.append({"month": m, "partial": m >= full, "payers": N, "one": pct(b[0], N, 1), "p2_4": pct(b[1], N, 1),
                    "p5_19": pct(b[2], N, 1), "p20": pct(b[3], N, 1), "days5": pct(f, N, 1)})
    return out


def behaviour(snap):
    """Four groups of accounts on the last day. Balance shares are of all money in funded accounts."""
    f, tot = snap["funded"], snap["fsum"]
    g = [("both", "Hold money and paid in 30 days", set(f) & snap["paid30"]),
         ("saver", "Hold money, never paid by card", set(f) - snap["ever"]),
         ("lapsed", "Hold money, paid before but not in 30 days", (set(f) & snap["ever"]) - snap["paid30"]),
         ("spent_out", "Paid in 30 days, now under $1", snap["paid30"] - set(f))]
    if any(0 < len(s) < K for *_x, s in g):
        return None
    return [{"id": i, "name": n, "accounts": len(s), "balance_pct": pct(sum(f.get(a, 0) for a in s), tot)} for i, n, s in g]


def payers_between(pay, last_day, days, back=0):
    e = ts_of(last_day) + DAY - back * DAY
    return len({a for ts, a, _v in pay if e - days * DAY <= ts < e})