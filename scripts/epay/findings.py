"""KPI values and the sentences at the top of the page. Wording follows the numbers; it never states a cause."""
from . import metrics as M


def change(a, b):
    return None if a is None or not b else round(100.0 * (a - b) / b, 1)


def points(a, b):
    return None if a is None or b is None else round(a - b, 1)


def parked(row, i):
    """Share of funded accounts (i=0, percent) or of money (i=1) that spent under 5% of its balance in 30 days."""
    g = row["groups"]
    if not g:
        return None
    if i == 1:
        return 100 * (g["none"][1] + g["lt5"][1])
    n = sum(c for c, _ in g.values())
    return 100 * (g["none"][0] + g["lt5"][0]) / n


def kpis(rows, pay, last_day):
    now, w, m = rows[-1], rows[-8], rows[-31]
    s = lambda k, n, back=0: sum(r[k] for r in rows[len(rows) - n - back:len(rows) - back])
    p = lambda n, back=0: M.payers_between(pay, last_day, n, back)
    earn = lambda r: 100 * r["earn"] / r["balance"]
    return {
        "balance": {"value": now["balance"], "chg7": change(now["balance"], w["balance"]), "chg30": change(now["balance"], m["balance"])},
        "net": {"value": s("net", 30), "chg30": change(s("net", 30), s("net", 30, 30)), "value7": s("net", 7), "chg7": change(s("net", 7), s("net", 7, 7))},
        "payers": {"value": p(30), "chg30": change(p(30), p(30, 30)), "value7": p(7), "chg7": change(p(7), p(7, 7))},
        "ratio": {"value": now["ratio"], "pp7": points(now["ratio"], w["ratio"]), "pp30": points(now["ratio"], m["ratio"])},
        "earn_share": {"value": earn(now), "pp7": points(earn(now), earn(w)), "pp30": points(earn(now), earn(m))},
        "parked_money": {"value": parked(now, 1), "pp7": points(parked(now, 1), parked(w, 1)), "pp30": points(parked(now, 1), parked(m, 1))},
        "parked_accounts": {"value": parked(now, 0), "pp7": points(parked(now, 0), parked(w, 0)), "pp30": points(parked(now, 0), parked(m, 0))},
    }


def usd(v):
    a = abs(v)
    return f"${v / 1e6:.2f}M" if a >= 1e6 else f"${v / 1e3:.1f}K" if a >= 1e3 else f"${v:.0f}"


def _dir(x, unit="%"):
    if x is None:
        return "with no earlier period to compare"
    if abs(x) < 0.5:
        return "about the same"
    return f"{'up' if x > 0 else 'down'} {abs(x):.0f}{unit}" if unit == "%" else f"{'up' if x > 0 else 'down'} {abs(x):.1f} points"


def headline(k):
    a, m = 100 - k["parked_accounts"]["value"], k["parked_money"]["value"]
    who = "Most accounts spend" if a >= 55 else "Few accounts spend" if a <= 45 else "About half of the accounts spend"
    what = "most of the money sits still" if m >= 55 else "most of the money is in use" if m <= 45 else "about half of the money sits still"
    link = ", but " if (a >= 55 and m >= 55) or (a <= 45 and m <= 45) else ", and "
    return who + link + what


def active_promo(day, promos):
    end = M.ts_of(day) + M.DAY
    return [p for p in promos if M.ts_of(p["start"]) < end and end - 30 * M.DAY < M.ts_of(p["end"])]


def findings(k, curves, cohorts, promos, last_day):
    out = []
    f = lambda i, t: out.append({"id": i, "text": t})
    f("ratio", f"Card spending net of refunds was {usd(k['net']['value'])} in the last 30 days, {_dir(k['net']['chg30'])} on the 30 days before. "
               f"That equals {k['ratio']['value']:.0f}% of the average balance, {_dir(k['ratio']['pp30'], 'pp')} on 30 days earlier.")
    f("earn", f"The Earn vault holds {k['earn_share']['value']:.0f}% of all balances, {_dir(k['earn_share']['pp30'], 'pp')} in 30 days. "
              f"Total balances are {usd(k['balance']['value'])}, {_dir(k['balance']['chg30'])}.")
    pr = [c for c in curves if c["kind"] != "month"]
    if pr:
        c = pr[-1]
        i = max((j for j, v in enumerate(c["weeks"]) if v is not None), default=None)
        ref = [x for x in curves if x["kind"] == "month" and i is not None and len(x["weeks"]) > i and x["weeks"][i] is not None]
        if i is not None and ref:
            r = ref[-1]
            d = c["weeks"][i] - r["weeks"][i]
            cmp_ = "about the same as" if abs(d) < 1 else "against"
            f("promo", f"In week {i + 1} after their first payment, {c['weeks'][i]:.0f}% of accounts that started in the {c['group']} window paid again, "
                       f"{cmp_} {r['weeks'][i]:.0f}% of other accounts that started in {month(r['group'])}.")
    full = [(c, x) for c in cohorts if not c["partial"] for x in c["cells"] if not x["partial"] and x["month"] > c["cohort"] and c["cohort"] >= "2026-09"]
    if full:
        c, x = max(full, key=lambda z: (z[1]["month"], z[0]["cohort"]))
        if x["any"] is not None and x["days5"] is not None:
            f("cohort", f"Of the {c['size']:,} accounts that first paid in {month(c['cohort'])}, {x['any']:.0f}% paid at least once in {month(x['month'])} "
                        f"and {x['days5']:.0f}% paid on five or more days.")
    a = active_promo(last_day, promos)
    if a:
        out.append({"id": "note", "text": "The last 30 days include the " + " and the ".join(p["name"] for p in a) + ", so growth in this period may not reflect normal use."})
    return out


def month(m):
    return ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"][int(m[5:7]) - 1]