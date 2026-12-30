"""Unit tests on made-up accounts. No network."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
from epay import build, chain, config as C, findings as F, metrics as M, net, privacy, store, validate as V  # noqa: E402

E = 10 ** 18
COLL, OUT = 900, 901
T0 = M.ts_of("2026-09-01")


def tx(day, tok, f, t, usd, sec=60, n=[0]):
    n[0] += 1
    ts = M.ts_of(day) + sec
    return (ts, ts, n[0], tok, f, t, int(usd * E))


def world(n=40, days=45):
    """n accounts. Everyone gets $100 on Sep 1. The first half pays $10 a day, the next quarter $1 once, the rest never."""
    acc = {i: T0 for i in range(1, n + 1)}
    x = [tx("2026-09-01", 0, OUT, a, 1000) for a in acc]
    for k in range(days):
        d = M.add_days("2026-09-02", k)
        x += [tx(d, 0, a, COLL, 10, 100) for a in range(1, n // 2 + 1)]
    x += [tx("2026-09-20", 0, a, COLL, 1, 200) for a in range(n // 2 + 1, 3 * n // 4 + 1)]
    return acc, sorted(x, key=lambda z: (z[1], z[2]))


class Decode(unittest.TestCase):
    def test_settlement_event(self):
        w = lambda *v: "0x" + "".join(hex(i)[2:].rjust(64, "0") for i in v)
        d = w(64, 160, 2, int(C.USDE, 16), int(C.USDC, 16), 2, 5 * E, 7 * 10 ** 6)
        self.assertEqual(chain.settlement_amounts(d), (5 * E, 7 * 10 ** 6))

    def test_settlement_unknown_token_stops(self):
        w = lambda *v: "0x" + "".join(hex(i)[2:].rjust(64, "0") for i in v)
        with self.assertRaises(ValueError):
            chain.settlement_amounts(w(64, 128, 1, 12345, 1, 9))

    def test_multicall_roundtrip(self):
        class Fake:
            def call(self, m, p):
                assert p[0]["data"].startswith("0x82ad56cb") and p[1] == "0x1"
                w = lambda v: hex(v)[2:].rjust(64, "0")
                item = lambda v: w(1) + w(64) + w(32) + w(v)
                return "0x" + w(32) + w(2) + w(64) + w(64 + 128) + item(11) + item(22)
        self.assertEqual(chain.multicall(Fake(), [(C.USDE, "0x70a08231" + "0" * 64)] * 2, "0x1"), [11, 22])

    def test_empty_log_index(self):
        self.assertEqual(chain.h2i("0x"), 0)


class Paging(unittest.TestCase):
    class Fake:
        """A log index with 2,500 events, 3 per block, and one block that holds 1,400."""
        def __init__(self):
            self.ev = [(b, i) for b in range(100, 900) for i in range(3)] + [(950, i) for i in range(1400)]

        def logs(self, a, b, page=1, **q):
            r = [{"blockNumber": hex(x), "logIndex": hex(i)} for x, i in self.ev if a <= x <= b]
            return r[(page - 1) * 1000: page * 1000]

    def test_every_event_once(self):
        f, got, done = self.Fake(), set(), []
        chain.walk(f, 0, 2000, 700, lambda p, d: (got.update((int(l["blockNumber"], 16), int(l["logIndex"], 16)) for l in p), done.append(d)))
        self.assertEqual(got, set(f.ev))
        self.assertEqual(done[-1], 2000)


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.acc, cls.x = world()
        cls.last = "2026-10-16"
        cls.res = M.daily(cls.x, cls.acc, {COLL}, {}, cls.last)
        cls.rows = M.add_ratio(cls.res["rows"])
        cls.by = {r["date"]: r for r in cls.rows}

    def test_balances(self):
        self.assertEqual(self.res["negatives"], 0)
        self.assertAlmostEqual(self.by["2026-09-01"]["balance"] or 0, 0)           # nobody paid yet: day is withheld
        self.assertAlmostEqual(self.by["2026-09-02"]["balance"], 40 * 1000 - 200)
        self.assertAlmostEqual(self.by[self.last]["usde"], 40000 - 20 * 10 * 45 - 10)

    def test_ratio(self):
        r = self.by[self.last]
        b = [self.by[d]["balance"] for d in M.day_range(M.add_days(self.last, -29), self.last)]
        net = sum(self.by[d]["net"] for d in M.day_range(M.add_days(self.last, -29), self.last))
        self.assertAlmostEqual(r["ratio"], 100 * net / (sum(b) / 30))
        self.assertIsNone(self.by["2026-09-20"]["ratio"])                           # fewer than 30 days of history

    def test_groups_add_up(self):
        rep = V.Report(self.last)
        V.series_checks(rep, [r for r in self.rows if r["date"] >= "2026-09-02"], self.last)
        self.assertEqual({c["id"]: c["status"] for c in rep.checks}["groups"], "pass")
        g = self.by[self.last]["groups"]
        self.assertEqual(sum(c for c, _ in g.values()), 40)

    def test_small_days_are_withheld(self):
        acc, x = world(n=8)
        rows = M.daily(x, acc, {COLL}, {}, "2026-09-10")["rows"]
        self.assertTrue(all(r["balance"] is None and r["net"] is None and r["payers"] is None for r in rows))

    def test_refund_lowers_net_only(self):
        acc, x = world()
        x = sorted(x + [tx("2026-09-10", 0, COLL, 1, 4, 300)], key=lambda z: (z[1], z[2]))
        a = {r["date"]: r for r in M.daily(x, acc, {COLL}, {}, "2026-09-12")["rows"]}["2026-09-10"]
        self.assertAlmostEqual(a["net"], 196)
        self.assertEqual(a["payments"], 20)

    def test_a_late_refund_does_not_make_a_payer(self):
        """Accounts 21 to 30 pay once on Sep 20. A refund on Oct 25, over 30 days later, must not count them as payers again."""
        acc, x = world(days=60)
        x = sorted(x + [tx("2026-10-25", 0, COLL, a, 0.5, 300) for a in (21, 22)], key=lambda z: (z[1], z[2]))
        pay, _ref = M.split(x, acc, {COLL})
        for last, want in (("2026-10-19", 30), ("2026-10-20", 20), ("2026-10-25", 20), ("2026-10-31", 20)):
            res = M.daily(x, acc, {COLL}, {}, last)
            self.assertEqual(res["rows"][-1]["payers30"], want, last)
            self.assertEqual(M.payers_between(pay, last, 30), want, last)
            self.assertEqual(len(res["snap"]["paid30"]), want, last)

    def test_earn_needs_a_price(self):
        acc, x = world()
        x = sorted(x + [tx("2026-09-03", 1, OUT, 1, 50, 5)], key=lambda z: (z[1], z[2]))
        with self.assertRaises(ValueError):
            M.daily(x, acc, {COLL}, {}, "2026-09-05")
        p = {d: 2 * E for d in M.day_range("2026-09-03", "2026-09-05")}
        r = {y["date"]: y for y in M.daily(x, acc, {COLL}, p, "2026-09-05")["rows"]}["2026-09-05"]
        self.assertAlmostEqual(r["earn"], 100)

    def test_unfunded_account_goes_negative(self):
        acc, x = world()
        self.assertGreater(M.daily(sorted(x + [tx("2026-09-04", 0, 39, OUT, 5000, 5)], key=lambda z: (z[1], z[2])), acc, {COLL}, {}, "2026-09-05")["negatives"], 0)

    def test_buckets(self):
        self.assertEqual([M.bucket(*a) for a in ((None, 100), (0, 100), (4, 100), (5, 100), (25, 100), (100, 100), (101, 100))],
                         ["none", "lt5", "lt5", "b5_25", "b25_100", "b25_100", "gt100"])


class Return(unittest.TestCase):
    def pay(self, plan):
        return sorted((M.ts_of(d) + 3600, a, E) for a, ds in plan.items() for d in ds)

    def test_cohort_partial_month_is_marked(self):
        p = self.pay({a: ["2026-09-05"] + (["2026-10-01"] if a <= 25 else []) for a in range(1, 51)})
        c = M.cohorts(p, "2026-10-15")[0]
        self.assertEqual((c["cohort"], c["size"]), ("2026-09", 50))
        self.assertEqual([(x["month"], x["partial"], x["any"]) for x in c["cells"]], [("2026-09", False, 100.0), ("2026-10", True, 50.0)])

    def test_small_cells_are_withheld(self):
        p = self.pay({a: ["2026-09-05"] + (["2026-10-01"] if a <= 6 else []) for a in range(1, 51)})
        self.assertIsNone(M.cohorts(p, "2026-10-31")[0]["cells"][1]["any"])
        self.assertEqual(M.cohorts(self.pay({a: ["2026-09-05"] for a in range(9)}), "2026-10-31"), [])

    def test_promo_group_and_equal_age(self):
        plan = {a: ["2026-11-10", "2026-11-18"] for a in range(1, 31)}
        plan.update({a: ["2026-11-28"] + (["2026-12-06"] if a <= 115 else []) for a in range(101, 141)})
        c = {x["group"]: x for x in M.curves(self.pay(plan), "2026-12-13")}
        self.assertEqual(c["Black Friday offer"]["weeks"], [37.5])       # only week 1 is complete for everyone
        self.assertEqual(c["2026-11"]["size"], 30)
        self.assertEqual(c["2026-11"]["weeks"][0], 100.0)

    def test_open_month_has_no_curve(self):
        self.assertEqual(M.curves(self.pay({a: ["2026-12-01"] for a in range(20)}), "2026-12-21"), [])

    def test_monthly_merges_small_months(self):
        p = self.pay({**{a: ["2026-06-05"] for a in range(5)}, **{a: ["2026-07-05"] for a in range(20, 40)}})
        m = M.monthly(p, [], [(M.ts_of("2026-07-09"), 3 * E, 2 * 10 ** 6)], "2026-07-20")
        self.assertEqual((len(m), m[0]["month"], m[0]["month_end"], m[0]["payers"], m[0]["settled"], m[0]["partial"]), (1, "2026-06", "2026-07", 25, 5.0, True))


class Words(unittest.TestCase):
    def k(self, a, m):
        return {"parked_accounts": {"value": a}, "parked_money": {"value": m}}

    def test_headline_follows_the_data(self):
        self.assertEqual(F.headline(self.k(27, 71)), "Most accounts spend, but most of the money sits still")
        self.assertEqual(F.headline(self.k(27, 30)), "Most accounts spend, and most of the money is in use")
        self.assertEqual(F.headline(self.k(80, 71)), "Few accounts spend, and most of the money sits still")
        self.assertEqual(F.headline(self.k(50, 50)), "About half of the accounts spend, and about half of the money sits still")

    def test_direction_words(self):
        self.assertEqual((F._dir(12.2), F._dir(-3.4, "pp"), F._dir(0.2)), ("up 12%", "down 3.4 points", "about the same"))

    def test_promo_note(self):
        self.assertEqual([p["id"] for p in F.active_promo("2026-12-10", C.PROMOS)], ["bf"])
        self.assertEqual(F.active_promo("2026-11-20", C.PROMOS), [])


class Safety(unittest.TestCase):
    def test_redaction(self):
        a = "0x" + "ab" * 20
        self.assertNotIn("abab", net.redact(f"failed for {a} and 0x{'cd' * 32}"))
        self.assertNotIn("cdcd", net.redact("0x" + "cd" * 32))

    def test_scan(self):
        self.assertTrue(privacy.scan_text('"0x' + "ab" * 20 + '"'))
        self.assertTrue(privacy.scan_text('"0x' + "ab" * 32 + '"'))
        self.assertFalse(privacy.scan_text(C.USDE))
        self.assertTrue(privacy.scan_counts({"x": [{"payers": 3}]}))
        self.assertTrue(privacy.scan_counts({"funded": [None, 40, 9]}))
        self.assertFalse(privacy.scan_counts({"payers": [None, 0, 10]}))

    def test_database_cannot_live_in_the_repo(self):
        with self.assertRaises(ValueError):
            store.Store(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state.sqlite"))

    def test_series_check_fails_over_tolerance(self):
        r = V.Report("2026-01-02")
        a, b = {"d1": 100, "d2": 100}, {"d1": 100.1, "d2": 103}
        r.series("x", "x", a, b, ["d1", "d2"], 0.5)
        r.series("y", "y", a, b, ["d1", "d2"], 0.5, exceptions={"d2": "known"})
        r.series("z", "z", a, {"d1": 100}, ["d1", "d2"], 0.5)
        self.assertEqual([c["status"] for c in r.checks], ["fail", "pass", "fail"])


class Unchanged(unittest.TestCase):
    A = {"generated_at": "a", "check_block": 1, "checks": [{"id": "x", "status": "pass", "detail": "10 accounts"}], "summary": {"pass": 1}}

    def test_a_second_run_on_the_same_day_is_not_a_change(self):
        b = dict(self.A, generated_at="b", check_block=2, checks=[{"id": "x", "status": "pass", "detail": "11 accounts"}])
        self.assertEqual(build.stable(self.A), build.stable(b))

    def test_a_new_status_or_value_is_a_change(self):
        b = dict(self.A, checks=[{"id": "x", "status": "note", "detail": "10 accounts"}])
        self.assertNotEqual(build.stable(self.A), build.stable(b))
        self.assertNotEqual(build.stable({"kpis": 1}), build.stable({"kpis": 2}))
        self.assertNotEqual(build.stable({"status": "stale"}), build.stable({"status": "ok"}))


if __name__ == "__main__":
    unittest.main()