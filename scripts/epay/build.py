"""One run: sync, compute, check, publish. Exit codes: 0 published or unchanged, 1 error, 2 a hard check failed."""
import csv
import datetime as dt
import io
import json
import os
import shutil
import urllib.request

from . import chain, config as C, findings as F, metrics as M, privacy, validate as V
from .net import UA, FetchError, Routescan, Rpc, http_json, redact, say
from .store import Store, default_path

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.path.join(ROOT, "data")
E18 = M.E18


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load(st):
    acc = {i: t for i, t in st.db.execute("SELECT id, ts FROM acct")}
    coll = {st.id(a) for a in C.COLLATERAL}
    keep = set(acc) | coll
    x = [(ts, b, l, tok, f, t, int(v)) for tok, b, l, ts, f, t, v in
         st.db.execute("SELECT tok, block, li, ts, f, t, v FROM xfer ORDER BY block, li") if f in keep or t in keep]
    settle = [(ts, int(a), int(b)) for ts, a, b in st.db.execute("SELECT ts, usde, usdc FROM settle ORDER BY block, li")]
    return acc, coll, x, settle


def sync_prices(st, rpc, last_day):
    """Earn share price at the last token transfer before each UTC midnight. Read once per day, then kept."""
    r = st.db.execute("SELECT min(ts) FROM xfer WHERE tok=1").fetchone()[0]
    if r is None:
        return {}
    have = {d for (d,) in st.db.execute("SELECT day FROM price")}
    for d in M.day_range(M.day(r), last_day):
        if d not in have:
            b = st.db.execute("SELECT max(block) FROM xfer WHERE tok=0 AND ts>=? AND ts<?", (M.ts_of(d), M.ts_of(d) + M.DAY)).fetchone()[0]
            v = chain.share_price(rpc, b)
            st.db.execute("INSERT INTO price VALUES(?,?,?)", (d, b, str(v)))
            st.db.commit()
    return {d: int(v) for d, v in st.db.execute("SELECT day, v FROM price")}


def reconcile(st, rpc, acc, coll, xfers, tip):
    """Rebuilt balance against balanceOf at one block, for every account ever created and both card contracts."""
    name = {i: a for a, i in st.ids.items()}
    ids = sorted(set(acc) | coll)
    out = {}
    for tok, token in ((0, C.USDE), (1, C.PUSDE)):
        b = {}
        for _ts, _b, _l, k, f, t, v in xfers:
            if k == tok:
                b[f] = b.get(f, 0) - v
                b[t] = b.get(t, 0) + v
        live = chain.balances(rpc, token, [name[i] for i in ids], hex(tip))
        out[tok] = (sum(1 for i, z in zip(ids, live) if b.get(i, 0) != z), len(ids), sum(b.get(i, 0) for i in ids), sum(live))
    return out


def llama():
    """Settlement and balances as DefiLlama reports them. Returns ({day: usd}, {day: usd})."""
    d = http_json("https://api.llama.fi/summary/dexs/ethena-pay")
    vol = {M.day(t): x for t, x in d["totalDataChart"]}
    p = http_json("https://api.llama.fi/protocol/ethena-pay")
    tvl = {M.day(x["date"] - 1): x["totalLiquidityUSD"] for x in p["chainTvls"]["Avalanche"]["tvl"] if x["date"] % M.DAY == 0}
    return vol, tvl


def ethenadash():
    u = "https://ethenadash.com/data/ethenapay-spending/download.csv"
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=40) as r:
        rows = list(csv.reader(io.StringIO(r.read().decode())))[1:]
    return {r[0]: (float(r[1] or 0), int(float(r[2] or 0))) for r in rows if len(r) > 2}


def outside_checks(rep, rows, pay, settle, last_day):
    st_day = {}
    for ts, a, b in settle:
        st_day[M.day(ts)] = st_day.get(M.day(ts), 0) + a / E18 + b / 1e6
    prev = M.add_days(last_day, -1)
    vol = None
    try:
        vol, tvl = llama()
        days = [d for d in sorted(st_day) if d <= prev]
        rep.series("llama_settle", "Card settlement per day, chain against DefiLlama", st_day, vol, days, C.TOL_SETTLEMENT_PCT,
                   exceptions=C.LLAMA_SETTLEMENT_EXCEPTIONS)
        rep.series("llama_settle_last", "Same, latest day (DefiLlama may still be updating)", st_day, vol,
                   [last_day] if last_day in st_day else days[-1:], C.TOL_SETTLEMENT_PCT, hard=False)
        bal = {r["date"]: r["balance"] for r in rows}
        rep.series("llama_balance", "Balances, chain against DefiLlama, last 14 days", bal, tvl, M.day_range(M.add_days(last_day, -14), prev), C.TOL_BALANCE_PCT)
        rep.series("llama_balance_all", "Same, all days both sources cover", bal, tvl,
                   [d for d in bal if bal[d] is not None and d in tvl], C.TOL_BALANCE_PCT, hard=False)
    except (FetchError, KeyError, ValueError) as e:
        rep.add("llama", "DefiLlama could not be read, comparison skipped", False, type(e).__name__, hard=False)
    try:
        ed, g, n = ethenadash(), {}, {}
        for ts, _a, v in pay:
            d = M.day(ts)
            g[d], n[d] = g.get(d, 0) + v / E18, n.get(d, 0) + 1
        days = [d for d in sorted(ed) if d in g and d <= prev]
        diff = [d for d in days if abs(ed[d][0] - g[d]) > 0.5 or ed[d][1] != n[d]]
        rep.add("ethenadash", "Card payments per day against EthenaDash (Dune)", bool(days) and len(diff) <= 0.02 * len(days),
                f"{len(days)} days compared, {len(days) - len(diff)} identical in amount and count", hard=False)
    except Exception as e:  # noqa: BLE001 (an optional third-party file)
        rep.add("ethenadash", "EthenaDash could not be read, comparison skipped", False, type(e).__name__, hard=False)
    return vol


def direct_check(rep, st, rs, last_day, tip):
    """Ask for card payments a second way, straight by recipient, and compare one by one."""
    frm = st.db.execute("SELECT min(block) FROM xfer WHERE ts>=?", (M.ts_of(M.add_days(last_day, -2)),)).fetchone()[0]
    a = {k: v[2] for k, v in chain.card_payments_direct(rs, frm, tip).items()}
    b = {(bl, li): int(v) for bl, li, v in st.db.execute("SELECT block, li, v FROM xfer WHERE tok=0 AND t=? AND block>=?", (st.id(C.COLLATERAL[0]), frm))}
    rep.add("direct", "Card payments of the last 3 days, read a second way, match one by one", a == b and bool(a), f"{len(a)} and {len(b)} payments")


def stable(o):
    """The part of a file that counts as data: no run times, and no check wording that follows the latest block."""
    if not isinstance(o, dict):
        return o
    o = {k: v for k, v in o.items() if k not in ("generated_at", "checked_at", "last_success", "check_block")}
    if "checks" in o:
        o["checks"] = [{k: v for k, v in c.items() if k != "detail"} for c in o["checks"]]
    return o


def publish(files):
    """Write everything to a staging folder, scan it, then move it in. Nothing is touched when no data changed."""
    stage = DATA + ".staging"
    shutil.rmtree(stage, ignore_errors=True)
    os.makedirs(stage)
    same = True
    for name, obj in files.items():
        with open(os.path.join(stage, name + ".json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(obj, f, separators=(",", ":"), ensure_ascii=True)
        try:
            old = json.load(open(os.path.join(DATA, name + ".json"), encoding="utf-8"))
        except (OSError, ValueError):
            old = None
        same = same and stable(old) == stable(json.loads(json.dumps(obj)))
    bad = privacy.scan_dir(stage)
    if bad:
        shutil.rmtree(stage)
        raise RuntimeError("privacy scan: " + "; ".join(bad[:5]))
    if not same:
        os.makedirs(DATA, exist_ok=True)
        for f in os.listdir(stage):
            os.replace(os.path.join(stage, f), os.path.join(DATA, f))
        if os.path.exists(os.path.join(DATA, "validation_failed.json")):
            os.remove(os.path.join(DATA, "validation_failed.json"))
    shutil.rmtree(stage)
    return not same


def mark_failed(reason, rep=None):
    """Keep the last good data and say so in health.json."""
    p = os.path.join(DATA, "health.json")
    try:
        h = json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        h = {"last_success": None}
    h.update(status="stale", checked_at=now(), reason=redact(reason)[:300])
    os.makedirs(DATA, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        json.dump(h, f)
    if rep:
        with open(os.path.join(DATA, "validation_failed.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(rep.as_dict(), f)


def columns(rows):
    R = lambda v, n=2: None if v is None else round(v, n)
    out = {"dates": [r["date"] for r in rows]}
    for k in ("usde", "earn", "balance", "net", "net7avg"):
        out[k] = [R(r[k], 0) for r in rows]
    for k in ("funded", "payers", "payers30", "payments"):
        out[k] = [r[k] for r in rows]
    out["earn_share"] = [R(100 * r["earn"] / r["balance"], 1) if r["balance"] else None for r in rows]
    for k in ("ratio", "bal_top10", "bal_top100", "bal_top1pct", "spend_top10", "spend_top100", "spend_top1pct"):
        out[k] = [R(r[k], 1) for r in rows]
    for i, kind in ((0, "acc"), (1, "money")):
        for b, _ in C.BUCKETS:
            out[f"{kind}_{b}"] = [None if not r["groups"] else R(100 * (r["groups"][b][0] / r["funded"] if i == 0 else r["groups"][b][1]), 1) for r in rows]
    return out


def run(offline=False):
    st = Store(default_path())
    if not st.ok():
        raise RuntimeError("the working database is damaged; delete the cache and run again")
    rs, rpc = Routescan(), Rpc()
    tip = int(rpc.call("eth_blockNumber", []), 16) - 600
    tip_ts = int(rpc.call("eth_getBlockByNumber", [hex(tip), False])["timestamp"], 16)
    last_day = M.add_days(M.day(tip_ts), -1)
    say("last complete day", last_day)
    if not offline:
        chain.sync_all(st, rs, tip, say)
    prices = sync_prices(st, rpc, last_day)
    acc, coll, xf, settle = load(st)
    rep = V.Report(last_day)

    rec = reconcile(st, rpc, acc, coll, xf, tip)
    if any(r[0] for r in rec.values()):                 # maybe a late indexer: read the last 300,000 blocks again, once
        say("balances differ, reading recent blocks again")
        for s in ("usde", "pusde", "registry", "pilot"):
            st.set_done(s, st.done(s, tip) - 300_000)
        chain.sync_all(st, rs, tip, say)
        acc, coll, xf, settle = load(st)
        rec = reconcile(st, rpc, acc, coll, xf, tip)
    for tok, nm in ((0, "USDe"), (1, "Earn shares")):
        bad, n, mine, live = rec[tok]
        rep.add(f"balance_{tok}", f"{nm}: rebuilt balance equals the token contract for every account", bad == 0 and mine == live,
                f"{n - bad} of {n} accounts equal, totals {mine / E18:,.2f} and {live / E18:,.2f}")
    sup = chain.read_uint(rpc, C.PUSDE, "0x18160ddd", hex(tip))
    allp = {}
    for f, t, v in st.db.execute("SELECT f, t, v FROM xfer WHERE tok=1"):
        allp[f], allp[t] = allp.get(f, 0) - int(v), allp.get(t, 0) + int(v)
    held = sum(v for v in allp.values() if v > 0)
    rep.add("earn_supply", "Earn shares rebuilt from transfers equal the token supply", held == sup, f"{held / E18:,.2f} and {sup / E18:,.2f}")
    dec = {t: chain.read_uint(rpc, t, "0x313ce567") for t in C.DECIMALS}
    rep.add("decimals", "Token decimals are as expected", dec == C.DECIMALS)
    lt = st.db.execute("SELECT max(ts) FROM xfer WHERE tok=0").fetchone()[0]
    rep.add("fresh", "Data is fresh", tip_ts - lt < 3600 and last_day >= M.add_days(now()[:10], -1), f"newest transfer is {(tip_ts - lt) // 60} minutes before the check block")
    direct_check(rep, st, rs, last_day, tip)
    dup = st.db.execute("SELECT count(*) - count(DISTINCT block * 100000 + li) FROM xfer").fetchone()[0]
    rep.add("dup", "No event is counted twice", dup == 0, f"{dup} duplicates")

    end = M.ts_of(last_day) + M.DAY
    xf = [x for x in xf if x[0] < end]
    settle = [x for x in settle if x[0] < end]
    acc = {a: t for a, t in acc.items() if t < end}
    pay, ref = M.split(xf, acc, coll)
    res = M.daily(xf, acc, coll, prices, last_day)
    rows, snap = M.add_ratio(res["rows"]), res["snap"]
    rep.add("replay", "No account balance goes below zero at any point", res["negatives"] == 0, f"{res['negatives']} cases")
    V.series_checks(rep, rows, last_day)
    px = [prices[d] for d in sorted(prices)]
    rep.add("price", "Earn share price is between 1.00 and 1.30 and never falls", all(E18 <= p <= 1.3 * E18 for p in px) and px == sorted(px), f"{px[-1] / E18:.5f} on {last_day}", hard=False)
    paid, got = sum(v for *_x, v in pay) - sum(v for *_x, v in ref), sum(a + b * 10 ** 12 for _t, a, b in settle)
    wk = sum(r["net"] for r in rows[-10:])
    rep.add("settled", "Settled amount never exceeds card payments net of refunds", got <= paid, f"{got / E18:,.0f} settled of {paid / E18:,.0f} paid")
    rep.add("unsettled", "Payments not yet settled are under 10 days of spending", (paid - got) / E18 < wk, f"{(paid - got) / E18:,.0f}", hard=False)
    vol = outside_checks(rep, rows, pay, settle, last_day)

    for c in rep.checks:
        say(f"[{c['status']}] {c['name']}: {c['detail']} {c.get('max_diff_pct') if c.get('max_diff_pct') is not None else ''} {c.get('worst_day') or ''}")
    if rep.failed():
        mark_failed("Failed checks: " + "; ".join(c["name"] for c in rep.failed()), rep)
        return 2

    k = F.kpis(rows, pay, last_day)
    co, cu, fr = M.cohorts(pay, last_day), M.curves(pay, last_day), M.frequency(pay, last_day)
    mon = M.monthly(pay, ref, settle, last_day)
    if vol:
        for m in mon:
            m["llama"] = round(sum(x for d, x in vol.items() if m["month"] <= d[:7] <= m["month_end"] and d <= last_day), 2)
    funnel = {"created": len(acc), "received": len(snap["received"]), "paid_ever": len(snap["ever"]), "funded": len(snap["funded"]), "paid_30d": len(snap["paid30"])}
    sm = {"last_complete_day": last_day, "headline": F.headline(k), "kpis": {a: {b: M.r2(v) for b, v in x.items()} for a, x in k.items()},
          "findings": F.findings(k, cu, co, C.PROMOS, last_day), "funnel": funnel, "behaviour": M.behaviour(snap),
          "share_price": round(prices[last_day] / E18, 5), "generated_at": now()}
    val = rep.as_dict()
    changed = publish({"summary": sm, "daily": columns(rows),
                       "retention": {"cohorts": co, "curves": cu, "frequency": fr}, "monthly": {"months": mon},
                       "events": {"events": C.EVENTS, "buckets": [{"id": i, "name": n} for i, n in C.BUCKETS]},
                       "validation": dict(val, check_block=tip, generated_at=now()),
                       "health": {"status": "ok", "last_complete_day": last_day, "notes": val["summary"]["note"], "checked_at": now(), "last_success": now()}})
    say("published" if changed else "no change", "requests:", rs.calls, "Routescan,", rpc.calls, "RPC")
    return 0