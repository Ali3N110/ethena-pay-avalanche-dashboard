"""Checks. A failed hard check stops publishing; a soft one is shown as a note. Details never name an account."""
from . import metrics as M
from .net import redact


def diff_pct(a, b):
    if a == b:
        return 0.0
    base = max(abs(a), abs(b))
    return abs(a - b) / base * 100.0 if base else 0.0


class Report:
    def __init__(self, last_day):
        self.last_day, self.checks = last_day, []

    def add(self, cid, name, ok, detail="", hard=True, **kw):
        self.checks.append({"id": cid, "name": name, "status": "pass" if ok else ("fail" if hard else "note"),
                            "detail": redact(detail), **kw})

    def series(self, cid, name, a, b, days, tol, hard=True, exceptions=None):
        """Every day must differ by at most tol percent. Days in `exceptions` are listed with their reason and skipped."""
        exceptions = exceptions or {}
        miss = [d for d in days if a.get(d) is None or b.get(d) is None]
        rows = [(diff_pct(a[d], b[d]), d) for d in days if d not in miss and d not in exceptions]
        worst = max(rows) if rows else (None, None)
        over = [d for x, d in rows if x > tol]
        det = f"{len(rows)} days compared, {len(over)} over tolerance" + (f", {len(miss)} days missing" if miss else "")
        used = {d: exceptions[d] for d in days if d in exceptions}
        self.add(cid, name, bool(rows) and not over and not miss, det, hard, tolerance_pct=tol,
                 max_diff_pct=None if worst[0] is None else round(worst[0], 3), worst_day=worst[1], days_over=over[:10], exceptions=used)

    def failed(self):
        return [c for c in self.checks if c["status"] == "fail"]

    def as_dict(self):
        return {"last_complete_day": self.last_day,
                "summary": {s: sum(1 for c in self.checks if c["status"] == s) for s in ("pass", "note", "fail")},
                "checks": self.checks}


def series_checks(rep, rows, last_day):
    want = M.day_range(rows[0]["date"], last_day)
    rep.add("days", "No missing days", [r["date"] for r in rows] == want, f"{len(rows)} of {len(want)} days")
    rec = rows[-60:]
    rep.add("filled", "Balance and spending exist for each of the last 60 days", all(r["balance"] is not None and r["net"] is not None for r in rec))
    neg = [(k, r["date"]) for r in rows for k in ("usde", "earn", "balance", "funded", "payers", "payments") if r[k] is not None and r[k] < 0]
    rep.add("nonneg", "No negative balances or counts", not neg, str(neg[:5]) if neg else "")
    j = []
    for k in ("balance", "payments", "payers"):
        for a, b in zip(rows[-31:], rows[-30:]):
            if a[k] and b[k] and not 0.1 < b[k] / a[k] < 10:
                j.append((k, b["date"]))
    rep.add("jumps", "No day in the last 30 moved by 10x or more", not j, str(j[:5]) if j else "")
    bad = [r["date"] for r in rows if r["groups"] and (sum(c for c, _ in r["groups"].values()) != r["funded"] or abs(sum(s for _, s in r["groups"].values()) - 1) > 1e-6)]
    rep.add("groups", "Spending groups add up to all funded accounts and all of their money", not bad, str(bad[:5]) if bad else "")