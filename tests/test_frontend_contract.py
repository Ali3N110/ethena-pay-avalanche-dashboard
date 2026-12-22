"""The page may only read what the pipeline publishes, and the published files must be safe and consistent."""
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from epay import config as C, privacy  # noqa: E402


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


def data(name):
    return json.loads(read(f"data/{name}.json"))


class Contract(unittest.TestCase):
    def test_every_chart_column_exists(self):
        src = read("assets/app.js")
        body = src[src.index("const SPECS"):src.index("const CURVE")]
        keys = set(re.findall(r"\bk: '(\w+)'", body))
        for p in re.findall(r"groupSeries\('(\w+)'\)", body):
            keys |= {p + b for b, _ in C.BUCKETS}
        self.assertGreaterEqual(len(keys), 21)
        d = data("daily")
        self.assertEqual([k for k in keys if k not in d], [])
        self.assertEqual({k for k, v in d.items() if len(v) != len(d["dates"])}, set())

    def test_charts_in_the_page_are_defined(self):
        ids = [i for g in re.findall(r'data-charts="([^"]+)"', read("index.html")) for i in g.split(",")]
        src = read("assets/app.js")
        self.assertEqual([i for i in ids if not re.search(rf"^    {i}: {{", src, re.M)], [])

    def test_summary_matches_daily(self):
        s, d = data("summary"), data("daily")
        k = s["kpis"]
        self.assertEqual(s["last_complete_day"], d["dates"][-1])
        self.assertAlmostEqual(k["balance"]["value"], d["balance"][-1], delta=1)
        self.assertAlmostEqual(k["net"]["value"], sum(d["net"][-30:]), delta=20)
        self.assertAlmostEqual(k["net"]["value7"], sum(d["net"][-7:]), delta=5)
        self.assertEqual(k["payers"]["value"], d["payers30"][-1])
        self.assertEqual(s["funnel"]["paid_30d"], d["payers30"][-1])
        self.assertAlmostEqual(k["parked_money"]["value"], d["money_none"][-1] + d["money_lt5"][-1], delta=0.11)
        self.assertAlmostEqual(k["parked_accounts"]["value"], d["acc_none"][-1] + d["acc_lt5"][-1], delta=0.11)
        for p in ("acc_", "money_"):
            for i in range(len(d["dates"])):
                v = [d[p + b][i] for b, _ in C.BUCKETS]
                if v[0] is not None:
                    self.assertAlmostEqual(sum(v), 100, delta=0.31)

    def test_published_data_is_private(self):
        self.assertEqual(privacy.scan_dir(DATA), [])

    def test_no_dash_or_hype(self):
        for f in ("index.html", "assets/app.js", "README.md", "scripts/epay/findings.py", "scripts/epay/build.py", "scripts/epay/config.py"):
            t = read(f)
            self.assertNotIn("\u2014", t, f)
            self.assertNotIn("\u2013", t, f)


if __name__ == "__main__":
    unittest.main()
