"""scripts/publish_macro.py: the public macro file is built by allowlist, and
each card's lamp follows the R components and gate thresholds."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from engine.config import TEMPLATE_PATH, load_config
from scripts import publish_macro as pm

CFG = load_config(TEMPLATE_PATH)

GATE = {"active": False, "consecutive_release_days": 0, "last_observation_date": "2026-12-08",
        "last_checked": "2026-12-10", "replay_note": "PRIVATE replay note"}

STATE = {
    "framework_version": "7.3.1",
    "as_of": "2026-12-01",
    "last_refreshed": "2026-12-10",
    "refresh_history_note": "PRIVATE history note",
    "breadth": {"PRIVATE": True},
    "source_freshness": {"ok": True},
    "restricted_regime": {
        "R": 3, "restricted": True, "score_threshold": 80, "kelly_multiplier": 0.125,
        "components": {"cape_gt_95pct": True, "hy_oas_lt_20pct": True,
                       "real_30y_gt_90pct": True, "net_liquidity_contracting": False},
    },
    "hard_gates": {
        "credit_stress": dict(GATE),
        "inflation_duration_shock": dict(GATE),
        "equity_deleveraging": {"active": False, "note": "PRIVATE daily-screen note"},
    },
    "readings": {
        "note": "PRIVATE readings note",
        "cape": {"value": 38.33, "date": "2026-12-01", "percentile": 97.8, "history_from": "1881-01-01",
                 "source": "shiller-csv"},
        "baa10y_spread": {"value": 1.55, "date": "2026-12-08", "percentile": 8.8},
        "real_30y": {"value": 3.24, "date": "2026-12-08", "percentile": 99.4},
        "hy_oas": {"value": 3.6, "date": "2026-12-08", "percentile": 94.4, "change_20d_bp": 30.0},
        "real_10y": {"value": 2.88, "date": "2026-12-08", "change_10d_bp": 9.0},
        "nominal_10y": {"value": 5.01, "date": "2026-12-08", "change_10d_bp": 20.0},
        "breakeven_5y5y": {"value": 2.08, "date": "2026-12-09", "change_10d_bp": -5.0},
        "net_liquidity_bn": {"value": 5774.2, "date": "2026-12-02", "contracting": False, "change_13w_bn": 5.5},
        "context": {
            "sofr": {"value": 3.91, "date": "2026-12-08"},
            "bamlc0a0cm": {"value": 0.95, "date": "2026-12-08", "percentile": 85.0},
            "nasdaq100": {"value": 26691.38, "date": "2026-12-08", "vs_200dma_pct": -5.28, "rsi14": 44.4},
        },
    },
}


def _cards(doc):
    return {c["id"]: c for g in doc["groups"] for c in g["cards"]}


class PublishMacroTests(unittest.TestCase):
    def test_only_allowlisted_keys_and_no_private_text(self):
        doc = pm.build(copy.deepcopy(STATE), CFG)
        self.assertEqual(set(doc), {"schema_version", "kind", "disclaimer", "date", "as_of", "headline",
                                    "framework_version", "regime", "hard_gate_active", "sources_ok", "groups",
                                    "history"})
        for c in _cards(doc).values():
            self.assertEqual(set(c), pm.CARD_KEYS)
        self.assertNotIn("PRIVATE", json.dumps(doc))

    def test_regime_and_lamps(self):
        doc = pm.build(copy.deepcopy(STATE), CFG)
        self.assertEqual(doc["regime"]["R"], 3)
        self.assertEqual(doc["regime"]["max"], 4)
        self.assertEqual(doc["regime"]["trigger_R"], 3)
        c = _cards(doc)
        self.assertEqual((c["cape"]["status"], c["cape"]["counts_toward_R"]), ("stressed", True))
        self.assertEqual((c["net_liquidity"]["status"], c["net_liquidity"]["counts_toward_R"]), ("neutral", False))
        self.assertIsNone(c["hy_oas"]["counts_toward_R"])
        self.assertEqual(c["hy_oas"]["display"], "360 bp")
        self.assertEqual(c["nominal_10y"]["status"], "warning")  # +20 bp against a 35 bp trigger
        self.assertEqual(c["breakeven_5y5y"]["status"], "neutral")
        self.assertEqual(c["ig_oas"]["status"], "warning")  # 85th percentile
        self.assertEqual(c["ndx_200d"]["status"], "warning")  # below its 200-day
        self.assertEqual(c["credit_stress"]["display"], "Off")
        self.assertEqual(doc["regime"]["size_vs_normal"], 0.5)
        self.assertEqual(doc["regime"]["score_threshold_normal"], 75)

    def test_active_gate_is_stressed(self):
        s = copy.deepcopy(STATE)
        s["hard_gates"]["credit_stress"].update(active=True, consecutive_release_days=2)
        doc = pm.build(s, CFG)
        c = _cards(doc)
        self.assertEqual(c["credit_stress"]["status"], "stressed")
        self.assertEqual(c["hy_oas"]["status"], "stressed")
        self.assertIn("2 so far", c["credit_stress"]["detail"])
        self.assertTrue(doc["hard_gate_active"])
        self.assertIn("emergency brake", doc["headline"])
        self.assertIn("no new picks", c["credit_stress"]["why"])

    def test_old_state_without_new_fields_still_builds(self):
        s = copy.deepcopy(STATE)
        for k in ("hy_oas", "real_10y", "nominal_10y", "breakeven_5y5y"):
            s["readings"][k] = {kk: v for kk, v in s["readings"][k].items() if not kk.startswith("change")}
        del s["readings"]["context"]
        c = _cards(pm.build(s, CFG))
        self.assertEqual(c["hy_oas"]["detail"], "20-day change —")
        self.assertNotIn("sofr", c)

    def test_every_card_has_plain_words(self):
        for c in _cards(pm.build(copy.deepcopy(STATE), CFG)).values():
            self.assertTrue(c["why"], c["id"])
            self.assertTrue(c["technical"], c["id"])
            self.assertNotEqual(c["label"], c["technical"], c["id"])

    def test_low_credit_premium_explains_why_red(self):
        c = _cards(pm.build(copy.deepcopy(STATE), CFG))["baa10y_spread"]
        self.assertEqual(c["status"], "stressed")
        self.assertIn("complacency", c["why"])

    def test_headline_names_the_signs_that_are_on(self):
        doc = pm.build(copy.deepcopy(STATE), CFG)
        self.assertTrue(doc["headline"].startswith("Three of the four warning signs are on: stocks are expensive,"))
        self.assertIn("restricted mode", doc["headline"])
        self.assertIn("half its usual size", doc["headline"])
        self.assertNotIn("Fed", doc["headline"])  # liquidity is off

    def test_headline_below_trigger(self):
        comp = {"cape_gt_95pct": True, "hy_oas_lt_20pct": True,
                "real_30y_gt_90pct": False, "net_liquidity_contracting": False}
        h = pm.headline(comp, 2, 3, False, False)
        self.assertEqual(h, "Two of the four warning signs are on: stocks are expensive and lenders are "
                            "pricing in very little risk. One more would put the screener in restricted "
                            "mode. For now it runs normally.")
        none = pm.headline({k: False for k in comp}, 0, 3, False, False)
        self.assertTrue(none.startswith("None of the four warning signs"))

    def test_no_readings_is_an_error(self):
        s = copy.deepcopy(STATE)
        del s["readings"]
        with self.assertRaises(ValueError):
            pm.build(s, CFG)


if __name__ == "__main__":
    unittest.main()


class WeekAndHistoryTests(unittest.TestCase):
    def _state(self):
        st = copy.deepcopy(STATE)
        rd = st["readings"]
        rd["baa10y_spread"]["week_ago"] = {"value": 1.50, "date": "2026-12-01"}
        rd["hy_oas"]["week_ago"] = {"value": 3.48, "date": "2026-12-01"}
        rd["real_30y"]["week_ago"] = {"value": 3.24, "date": "2026-12-01"}
        rd["net_liquidity_bn"]["week_ago"] = {"value": 5800.0, "date": "2026-11-25"}
        rd["context"]["nasdaq100"]["week_ago"] = {"value": 26000, "date": "2026-12-01",
                                                  "vs_200dma_pct": -3.0, "rsi14": 50.2}
        return st

    def test_week_change_in_card_units(self):
        c = _cards(pm.build(self._state(), CFG))
        self.assertEqual(c["baa10y_spread"]["week"], {"dir": "up", "text": "+0.05 pts", "since": "2026-12-01"})
        self.assertEqual(c["hy_oas"]["week"]["text"], "+12 bp")
        self.assertEqual(c["real_30y"]["week"], {"dir": "flat", "text": "no change", "since": "2026-12-01"})
        self.assertEqual(c["net_liquidity"]["week"], {"dir": "down", "text": "−$26 bn", "since": "2026-11-25"})
        self.assertEqual(c["ndx_200d"]["week"]["text"], "−2.3 pts")
        self.assertEqual(c["ndx_rsi"]["week"]["text"], "−6")
        for k in ("cape", "nominal_10y", "credit_stress", "sofr"):
            self.assertIsNone(c[k]["week"], k)  # no week_ago, or a gate card
        for card in c.values():
            if card["week"]:
                self.assertEqual(set(card["week"]), pm.WEEK_KEYS)

    def test_history_merges_seed_prev_and_today(self):
        seed = [{"date": "2026-11-30", "R": 4}, {"date": "2026-12-02", "R": 4}, {"date": "bad"}]
        prev = [{"date": "2026-12-02", "R": 3}, {"date": "2026-12-09", "R": 2}, {"date": "2026-12-10", "R": 1}]
        doc = pm.build(self._state(), CFG, prev_history=prev, seed_history=seed)
        self.assertEqual(doc["history"], [{"date": "2026-11-30", "R": 4}, {"date": "2026-12-02", "R": 3},
                                          {"date": "2026-12-09", "R": 2}, {"date": "2026-12-10", "R": 3}])
        for e in doc["history"]:
            self.assertEqual(set(e), pm.HISTORY_KEYS)
        # a week before 2026-12-10 is 12-03; the last day on or before it is 12-02
        self.assertEqual((doc["regime"]["R_week_ago"], doc["regime"]["R_week_ago_date"]), (3, "2026-12-02"))

    def test_no_week_ago_R_across_a_gap(self):
        doc = pm.build(self._state(), CFG, prev_history=[{"date": "2026-11-20", "R": 4}])
        self.assertIsNone(doc["regime"]["R_week_ago"])
        self.assertEqual(len(pm.build(self._state(), CFG)["history"]), 1)

    def test_main_carries_history_forward_and_survives_a_bad_prev_file(self):
        d = Path(tempfile.mkdtemp())
        (d / "data" / "state").mkdir(parents=True)
        (d / "data" / "state" / "macro-latest.json").write_text(json.dumps(self._state()))
        (d / "data" / "state" / "config.yaml").write_text(Path(TEMPLATE_PATH).read_text())
        out = d / "site" / "public-data" / "macro.json"
        out.parent.mkdir(parents=True)
        out.write_text("{not json")
        (out.parent / "macro-history-seed.json").write_text(json.dumps(
            {"schema_version": 1, "kind": pm.SEED_KIND, "history": [{"date": "2026-12-03", "R": 4}]}))
        self.assertEqual(pm.main(["--data", str(d / "data"), "--out", str(out)]), 0)
        doc = json.loads(out.read_text())
        self.assertEqual(doc["history"], [{"date": "2026-12-03", "R": 4}, {"date": "2026-12-10", "R": 3}])
        self.assertEqual(doc["regime"]["R_week_ago"], 4)
