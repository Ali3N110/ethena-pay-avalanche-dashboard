"""HTTP, Routescan and JSON-RPC helpers. Standard library only. Nothing here prints an address or a request body."""
import json
import random
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (compatible; ethena-pay-avalanche-dashboard)"
ROUTESCAN = "https://api.routescan.io/v2/network/mainnet/evm/43114/etherscan/api"
# The first three answer calls at old blocks; the others only near the tip. All are free and need no key.
RPCS = ["https://api.avax.network/ext/bc/C/rpc", "https://avalanche-mainnet.gateway.tenderly.co",
        "https://avalanche.api.onfinality.io/public/ext/bc/C/rpc", "https://avalanche.drpc.org",
        "https://avalanche-c-chain-rpc.publicnode.com"]
HEX = re.compile(r"0x[0-9a-fA-F]{40,}")


class FetchError(RuntimeError):
    pass


def redact(s):
    """Run logs are public. Any address, topic or hash is cut before it reaches them."""
    return HEX.sub("0x<redacted>", str(s))


def say(*a):
    print(redact(" ".join(str(x) for x in a)), flush=True)


def http_json(url, body=None, tries=6, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    h = {"User-Agent": UA, "Accept": "application/json"}
    if data is not None:
        h["Content-Type"] = "application/json"
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code not in (408, 425, 429, 500, 502, 503, 504, 520, 522, 524):
                break
            wait = (12 if e.code == 429 else 2) * (i + 1)
        except Exception as e:  # noqa: BLE001 (network, timeout, bad JSON)
            last, wait = type(e).__name__, 2 * (i + 1)
        if i < tries - 1:
            time.sleep(wait + random.random())
    raise FetchError(f"{url.split('?')[0]}: {last}")


class Routescan:
    """One request at a time, at least `gap` seconds apart (the keyless limit is about 2 per second)."""

    def __init__(self, gap=0.6):
        self.gap, self.last, self.calls = gap, 0.0, 0

    def logs(self, frm, to, page=1, **q):
        p = dict(module="logs", action="getLogs", fromBlock=frm, toBlock=to, page=page, offset=1000, **q)
        for i in range(8):
            w = self.last + self.gap - time.time()
            if w > 0:
                time.sleep(w)
            self.last = time.time()
            self.calls += 1
            d = http_json(ROUTESCAN + "?" + urllib.parse.urlencode(p))
            r, msg = d.get("result"), str(d.get("message", "")).lower()
            if isinstance(r, list):
                return r
            # Only an explicit "no records" is an empty answer. Anything else is an error and is retried.
            if "no records" in msg or "no logs" in msg:
                return []
            time.sleep(3 * (i + 1))
        raise FetchError("routescan getLogs: " + redact(msg)[:120])


class Rpc:
    """Tries each endpoint in turn. An endpoint that rate limits is rested for the rest of its penalty."""

    def __init__(self, urls=RPCS):
        self.urls, self.rest, self.calls, self.lock = list(urls), {}, 0, threading.Lock()

    def call(self, method, params, rounds=4, timeout=40):
        errs = {}
        for r in range(rounds):
            for u in self.urls:
                if self.rest.get(u, 0) > time.time():
                    errs.setdefault(u, "resting after a rate limit")
                    continue
                self.calls += 1
                try:
                    req = urllib.request.Request(u, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
                                                 headers={"User-Agent": UA, "Content-Type": "application/json"})
                    with urllib.request.urlopen(req, timeout=timeout) as resp:
                        d = json.loads(resp.read().decode())
                    if d.get("result") not in (None, "0x"):
                        return d["result"]
                    errs[u] = redact((d.get("error") or {}).get("message", "empty result"))[:80]
                except urllib.error.HTTPError as e:
                    errs[u] = f"HTTP {e.code}"
                    if e.code == 429:
                        ra = e.headers.get("Retry-After") or "30"
                        with self.lock:
                            self.rest[u] = time.time() + (int(ra) if ra.isdigit() else 30)
                except Exception as e:  # noqa: BLE001
                    errs[u] = type(e).__name__
            time.sleep(2 * (r + 1))
        raise FetchError(f"{method}: " + "; ".join(f"{u.split('/')[2]} {m}" for u, m in errs.items()))