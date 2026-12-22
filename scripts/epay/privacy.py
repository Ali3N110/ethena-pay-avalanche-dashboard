"""Refuses to publish anything that could point at one account."""
import json
import os
import re

from . import config as C

ADDR = re.compile(r"0x[0-9a-fA-F]{40}(?![0-9a-fA-F])")
LONG = re.compile(r"0x[0-9a-fA-F]{41,}")
COUNT_KEYS = {"payers", "payers30", "funded", "accounts", "size", "received", "paid_ever", "paid_30d", "created"}


def scan_text(text):
    bad = {a.lower() for a in ADDR.findall(text)} - C.PUBLIC_CONTRACTS
    return [f"{len(bad)} address(es) that are not known contracts"] * bool(bad) + ["a transaction hash or topic"] * bool(LONG.search(text))


def scan_counts(x, path=""):
    out = []
    if isinstance(x, dict):
        for k, v in x.items():
            vals = v if isinstance(v, list) else [v]
            if k in COUNT_KEYS and any(isinstance(n, (int, float)) and 0 < n < C.MIN_GROUP for n in vals):
                out.append(f"{path}/{k}: a group under {C.MIN_GROUP} accounts")
            out += scan_counts(v, f"{path}/{k}")
    elif isinstance(x, list):
        for v in x:
            if isinstance(v, (dict, list)):
                out += scan_counts(v, path)
    return out


def scan_dir(d):
    out = []
    for root, _dirs, files in os.walk(d):
        for f in files:
            p = os.path.join(root, f)
            if not f.endswith(".json"):
                out.append(f"{f}: only JSON aggregates belong in data/")
                continue
            with open(p, encoding="utf-8") as fh:
                t = fh.read()
            out += [f"{f}: {m}" for m in scan_text(t) + scan_counts(json.loads(t))]
    return out