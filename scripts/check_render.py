"""Open the page in headless Chrome or Edge and confirm that every chart and table draws, in several views.

Usage: python scripts/check_render.py [--browser PATH]
"""
import argparse
import functools
import http.server
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIEWS = [("daily, 90D", "grain=d&range=90"), ("daily, 7D", "grain=d&range=7"), ("daily, all", "grain=d&range=0"),
         ("weekly, all", "grain=w&range=0"), ("weekly, 30D", "grain=w&range=30")]
CANDIDATES = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]
FILLED = [("headline", r'id="h-answer">(?!Loading|The data could)[^<]{10,}'), ("findings", r'id="findings"[^>]*><li>'), ("split", r'id="split"><div class="row">'),
          ("kpis", r'id="kpis"[^>]*><div class="kpi">'), ("months", r'id="months"[^>]*><table'), ("behaviour", r'id="behaviour"[^>]*><(table|p)'),
          ("funnel", r'id="funnel"[^>]*><h3>'), ("cohorts", r'id="cohorts"[^>]*><div class="seg"'), ("frequency", r'id="frequency"[^>]*><table'),
          ("checks", r'id="checks"[^>]*><table')]


def find_browser(explicit):
    for c in ([explicit] if explicit else []) + CANDIDATES:
        p = shutil.which(c) or (c if os.path.isfile(c) else None)
        if p:
            return p
    sys.exit("no Chrome, Chromium or Edge found; pass --browser")


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def dump(browser, url):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as prof:
        return subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run", f"--user-data-dir={prof}",
                               "--window-size=1280,900", "--virtual-time-budget=15000", "--dump-dom", url],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120).stdout


def check(dom):
    cards = re.findall(r'<article (?=[^>]*id="c-(\w+)")[^>]*>(.*?)</article>', dom, re.S)
    bad = [f"{i}: {'error' if 'chart-error' in h else 'never drew'}" for i, h in cards if 'class="uplot' not in h]
    bad += [f"{n}: empty" for n, pat in FILLED if not re.search(pat, dom)]
    if "NaN" in re.sub(r"<script.*?</script>", "", dom, flags=re.S) or "undefined" in dom:
        bad.append("NaN or undefined in the page")
    return cards, bad


class Server(http.server.ThreadingHTTPServer):
    request_queue_size = 64          # the default of 5 refuses some of the page's parallel requests


def view(browser, url):
    dom = dump(browser, url)
    cards, bad = check(dom)
    if bad:                          # one retry: a loaded runner can end the virtual clock before a file arrives
        cards, bad = check(dump(browser, url))
    return cards, bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--browser")
    browser = find_browser(ap.parse_args().browser)
    srv = Server(("127.0.0.1", 0), functools.partial(Quiet, directory=ROOT))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base, failed = f"http://127.0.0.1:{srv.server_address[1]}/?", False
    with ThreadPoolExecutor(2) as ex:
        for (name, _q), (cards, bad) in zip(VIEWS, ex.map(lambda v: view(browser, base + v[1]), VIEWS)):
            ok = len(cards) == 9 and not bad
            failed |= not ok
            print(f"{'PASS' if ok else 'FAIL'}  {name:12} {len(cards)} charts" + (": " + "; ".join(bad) if bad else ""))
    srv.shutdown()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
