"""scripts/macro_refresh.py's failure handling, without the network: every
fetch is patched. The case that matters is the 2026-11-24..12-09 outage, when
one CAPE source being down froze the whole refresh."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from engine.config import TEMPLATE_PATH, load_config
from scripts import macro_refresh as mr

CFG = load_config(TEMPLATE_PATH)


def _daily(n, start=1.0, step=0.01):
    # n weekday-ish closes ending 2026-12-08, oldest first
    from datetime import date, timedelta
    end = date(2026, 12, 8)
    return [((end - timedelta(days=n - 1 - i)).isoformat(), start + i * step) for i in range(n)]


def _fake_fred(series_id):
    return _daily(400, start=2.0 if series_id != "WALCL" else 6_800_000.0)


def _state():
    gate = {"active": False, "consecutive_release_days": 0, "last_observation_date": "2026-11-19"}
    return {
        "last_refreshed": "2026-11-22",
        "hard_gates": {"credit_stress": dict(gate), "inflation_duration_shock": dict(gate),
                       "equity_deleveraging": {"active": False}},
        "restricted_regime": {"R": 3, "components": {"cape_gt_95pct": True}},
        "source_freshness": {"latest_observation_by_series": {"CAPE": "2026-11-20"}},
    }


class MacroRefreshCapeOutageTests(unittest.TestCase):
    def _run(self, cape_side_effect, state=None):
        d = Path(tempfile.mkdtemp())
        (d / "state").mkdir()
        (d / "state" / "macro-latest.json").write_text(json.dumps(state or _state()))
        with mock.patch.object(mr.sources, "fetch_fred_series", side_effect=_fake_fred), \
             mock.patch.object(mr.sources, "fetch_cape_series_with_source", side_effect=cape_side_effect), \
             mock.patch.object(mr.time, "sleep"):
            m, lines = mr.refresh_macro(d, CFG, "2026-12-09")
        return m, lines, json.loads((d / "state" / "macro-latest.json").read_text())

    def test_all_cape_sources_down_carries_forward_and_still_writes(self):
        m, lines, written = self._run(RuntimeError("every CAPE source failed: multpl: refused"))
        self.assertEqual(written["last_refreshed"], "2026-12-09")
        self.assertTrue(written["restricted_regime"]["components"]["cape_gt_95pct"])
        self.assertEqual(written["source_freshness"]["latest_observation_by_series"]["CAPE"], "2026-11-20")
        self.assertEqual(written["readings"]["cape"]["carried_forward_on"], "2026-12-09")
        self.assertTrue(any("CARRIED FORWARD" in l for l in lines))
        self.assertIn("carried forward", mr.slack_summary(m))

    def test_no_earlier_cape_reading_is_still_fatal(self):
        state = _state()
        state["restricted_regime"] = {}
        with self.assertRaises(RuntimeError):
            self._run(RuntimeError("every CAPE source failed"), state)

    def test_fallback_source_is_recorded_with_value_and_percentile(self):
        cape = [(d, 20 + i / 10) for i, (d, _) in enumerate(_daily(300))]
        m, _, written = self._run(lambda: (cape, "shiller-csv (github datasets)", ["multpl: refused"]))
        r = written["readings"]["cape"]
        self.assertEqual(r["source"], "shiller-csv (github datasets)")
        self.assertEqual(r["value"], cape[-1][1])
        self.assertGreater(r["percentile"], 99)
        self.assertTrue(m["_post_summary"])  # first refresh of the day
        self.assertNotIn("_post_summary", written)


class RsiTests(unittest.TestCase):
    def test_only_rising_closes_is_100(self):
        self.assertEqual(mr._rsi([float(i) for i in range(30)]), 100.0)

    def test_too_short_is_none(self):
        self.assertIsNone(mr._rsi([1.0] * 10))


class ReadingsTests(unittest.TestCase):
    def test_gate_inputs_carry_percentile_window_and_change(self):
        d = Path(tempfile.mkdtemp())
        (d / "state").mkdir()
        (d / "state" / "macro-latest.json").write_text(json.dumps(_state()))
        cape = [(dt, 20 + i / 10) for i, (dt, _) in enumerate(_daily(300))]
        with mock.patch.object(mr.sources, "fetch_fred_series", side_effect=_fake_fred), \
             mock.patch.object(mr.sources, "fetch_cape_series_with_source", return_value=(cape, "multpl", [])), \
             mock.patch.object(mr.time, "sleep"):
            mr.refresh_macro(d, CFG, "2026-12-09")
        rd = json.loads((d / "state" / "macro-latest.json").read_text())["readings"]
        # _fake_fred rises 0.01 a day, so 20 observations back is 20 bp lower
        self.assertAlmostEqual(rd["hy_oas"]["change_20d_bp"], 20.0)
        self.assertAlmostEqual(rd["nominal_10y"]["change_10d_bp"], 10.0)
        for k in ("cape", "baa10y_spread", "hy_oas", "real_10y", "breakeven_5y5y", "net_liquidity_bn"):
            self.assertIn("percentile", rd[k], k)
            self.assertIn("history_from", rd[k], k)
        self.assertIn("change_13w_bn", rd["net_liquidity_bn"])
        # one observation a day, rising 0.01: the week-ago reading is 7 days back
        self.assertEqual(rd["baa10y_spread"]["week_ago"]["date"], "2026-12-01")
        self.assertAlmostEqual(rd["baa10y_spread"]["value"] - rd["baa10y_spread"]["week_ago"]["value"], 0.07)
        self.assertEqual(rd["net_liquidity_bn"]["week_ago"]["date"], "2026-12-01")
        self.assertIsNone(rd["cape"].get("week_ago"))  # not added to CAPE
        ndx = rd["context"]["nasdaq100"]["week_ago"]
        self.assertEqual(ndx["date"], "2026-12-01")
        self.assertIn("vs_200dma_pct", ndx)

    def test_week_ago_skips_monthly_and_gappy_series(self):
        monthly = [("2026-10-01", 1.0), ("2026-11-01", 2.0), ("2026-12-01", 3.0)]
        self.assertIsNone(mr._week_ago(monthly))
        weekly = [("2026-11-18", 1.0), ("2026-11-25", 2.0), ("2026-12-02", 3.0)]
        self.assertEqual(mr._week_ago(weekly), {"value": 2.0, "date": "2026-11-25"})
        # Friday's latest, nothing between the Wednesday before last and today
        gap = [("2026-11-20", 1.0), ("2026-12-04", 2.0)]
        self.assertIsNone(mr._week_ago(gap))
        self.assertIsNone(mr._week_ago([]))
