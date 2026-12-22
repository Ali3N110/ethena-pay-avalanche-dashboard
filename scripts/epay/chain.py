"""Reads from the chain: event logs through Routescan, contract state through JSON-RPC."""
from concurrent.futures import ThreadPoolExecutor

from . import config as C

OVERLAP = 3000      # blocks read again on every run, in case the indexer was late
TOKEN_ID = {C.USDE: 0, C.PUSDE: 1}


def h2i(x):
    return int(x, 16) if x not in ("0x", "", None) else 0


def topic_addr(t):
    return "0x" + t[-40:].lower()


def pad(a):
    return "0x" + "0" * 24 + a[2:].lower()


def words(d):
    d = d[2:]
    return [int(d[i:i + 64], 16) for i in range(0, len(d), 64)]


def settlement_amounts(data):
    """(USDe in 1e18 units, USDC in 1e6 units) from a Liquidation event: two dynamic arrays, assets and amounts."""
    w = words(data)
    a, m = w[0] // 32, w[1] // 32
    if w[a] != w[m]:
        raise ValueError("settlement event: assets and amounts differ in length")
    got = {}
    for k, v in zip(w[a + 1:a + 1 + w[a]], w[m + 1:m + 1 + w[m]]):
        got[k] = got.get(k, 0) + v
    extra = set(got) - {int(C.USDE, 16), int(C.USDC, 16)}
    if any(got[k] for k in extra):
        raise ValueError("settlement event: paid in a token this script does not know")
    return got.get(int(C.USDE, 16), 0), got.get(int(C.USDC, 16), 0)


def walk(rs, frm, to, span, save, **q):
    """Read every log in [frm, to]. `save(logs, done_block)` is called after each page, so a stopped run resumes."""
    cur = frm
    while cur <= to:
        end = min(cur + span - 1, to)
        page = rs.logs(cur, end, **q)
        if len(page) < 1000:
            save(page, end)
            cur = end + 1
            continue
        last = max(h2i(l["blockNumber"]) for l in page)
        if last == cur:                      # one block with 1,000 or more logs: page through that block alone
            n, more = 1, rs.logs(cur, cur, page=1, **q)
            save(more, cur - 1)
            while len(more) == 1000:
                n += 1
                more = rs.logs(cur, cur, page=n, **q)
                save(more, cur - 1)
            save([], cur)
            cur += 1
        else:
            save(page, last - 1)             # the last block of a full page may be cut, so it is read again
            cur = last


def sync_transfers(st, rs, token, name, start, tip, span):
    tok = TOKEN_ID[token]

    def save(page, done):
        rows = [(tok, h2i(l["blockNumber"]), h2i(l["logIndex"]), h2i(l["timeStamp"]), st.id(topic_addr(l["topics"][1])),
                 st.id(topic_addr(l["topics"][2])), str(h2i(l["data"]))) for l in page]
        st.db.executemany("INSERT OR IGNORE INTO xfer VALUES(?,?,?,?,?,?,?)", rows)
        st.set_done(name, done)
    walk(rs, max(start, st.done(name, start) - OVERLAP), tip, span, save, address=token, topic0=C.TRANSFER)


def sync_accounts(st, rs, name, address, start, tip, span):
    def save(page, done):
        for l in page:
            if l["topics"][0] in C.ACCOUNT_CREATED:
                st.db.execute("INSERT INTO acct VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET ts=min(ts, excluded.ts), pilot=min(pilot, excluded.pilot)",
                              (st.id(topic_addr(l["topics"][2])), h2i(l["timeStamp"]), int(name == "pilot")))
        st.set_done(name, done)
    walk(rs, max(start, st.done(name, start) - OVERLAP), tip, span, save, address=address)


def sync_settlements(st, rs, name, address, topic0, start, tip, span):
    def save(page, done):
        for l in page:
            usde, usdc = settlement_amounts(l["data"])
            st.db.execute("INSERT OR IGNORE INTO settle VALUES(?,?,?,?,?)",
                          (h2i(l["blockNumber"]), h2i(l["logIndex"]), h2i(l["timeStamp"]), str(usde), str(usdc)))
        st.set_done(name, done)
    walk(rs, max(start, st.done(name, start) - OVERLAP), tip, span, save, address=address, topic0=topic0,
         topic1=pad(C.COLLATERAL[0]), topic0_1_opr="and")


def sync_all(st, rs, tip, say=lambda *a: None):
    for name, a in C.REGISTRIES.items():
        sync_accounts(st, rs, name, a, C.START_BLOCK, tip, 320_000)
        say("synced", name, "requests", rs.calls)
    for name, (a, t) in C.SETTLEMENT.items():
        sync_settlements(st, rs, name, a, t, C.START_BLOCK, tip, 2_000_000)
    sync_transfers(st, rs, C.PUSDE, "pusde", 93_000_000, tip, 1_000_000)
    say("synced settlements and Earn transfers, requests", rs.calls)
    sync_transfers(st, rs, C.USDE, "usde", C.START_BLOCK, tip, 160_000)
    say("synced USDe transfers, requests", rs.calls)


def card_payments_direct(rs, frm, to):
    """Second path for card payments: only transfers into the card contract, asked for directly."""
    out = {}

    def save(page, done):
        for l in page:
            out[(h2i(l["blockNumber"]), h2i(l["logIndex"]))] = (h2i(l["timeStamp"]), topic_addr(l["topics"][1]), h2i(l["data"]))
    walk(rs, frm, to, 160_000, save, address=C.USDE, topic0=C.TRANSFER, topic2=pad(C.COLLATERAL[0]), topic0_2_opr="and")
    return out


def _w(n):
    return hex(n)[2:].rjust(64, "0")


def multicall(rpc, calls, block):
    """Multicall3.aggregate3. Returns one integer per call; a failed inner call raises."""
    offs, enc, o = [], "", 32 * len(calls)
    for to, data in calls:
        d = data[2:]
        n = len(d) // 2
        body = to[2:].rjust(64, "0") + _w(1) + _w(96) + _w(n) + d.ljust((n + 31) // 32 * 64, "0")
        offs.append(_w(o))
        enc += body
        o += len(body) // 2
    r = words(rpc.call("eth_call", [{"to": C.MULTICALL3, "data": "0x82ad56cb" + _w(32) + _w(len(calls)) + "".join(offs) + enc}, block]))
    base, out = r[0] // 32, []
    for i in range(r[base]):
        s = base + 1 + r[base + 1 + i] // 32
        if not r[s] or not r[s + 2]:
            raise ValueError("an inner balance call failed")
        out.append(r[s + 3])
    if len(out) != len(calls):
        raise ValueError("multicall returned a different number of results")
    return out


def balances(rpc, token, addrs, block, group=400, workers=3):
    chunks = [addrs[i:i + group] for i in range(0, len(addrs), group)]
    with ThreadPoolExecutor(workers) as ex:
        res = ex.map(lambda c: multicall(rpc, [(token, "0x70a08231" + pad(a)[2:]) for a in c], block), chunks)
        return [v for r in res for v in r]


def read_uint(rpc, to, selector, block="latest"):
    return int(rpc.call("eth_call", [{"to": to, "data": selector}, block]), 16)


def share_price(rpc, block):
    return read_uint(rpc, C.VAULT, "0x5b1dac60", hex(block))        # getSharePrice()