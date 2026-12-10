#!/usr/bin/env python3
"""Build the public macro dashboard file (public-data/macro.json) from the
private state/macro-latest.json (ADR 0025).

Same ALLOWLIST design as sanitize.py (ADR 0002): every output field is copied
in by name from `readings`, `restricted_regime` and `hard_gates`, which hold
public market data (FRED series, Shiller CAPE) and the framework's own published
throttle. Nothing else in the private file is read: not `breadth`, not
`hard_gates.*.note` free text, not `refresh_history_note`.

Each card also gets a status lamp, decided here and not in the web app, so the
rules sit next to the engine config they read:
  stressed  the reading counts toward R, or its hard gate has fired
  warning   it is closing in (within the warning band below, or half-way to a
            gate trigger)
  neutral   neither

Usage (from the public repo's root):
    python -m scripts.publish_macro --data /path/to/leaps-hunter-data [--out public-data/macro.json]
Exits non-zero, writing nothing, if the macro state has no `readings` block yet.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from engine.config import get, load_config

SCHEMA_VERSION = 1
KIND = "public-macro"
DISCLAIMER = (
    "Public market data (FRED, Shiller CAPE) read through a rules-based research framework. "
    "Not financial advice."
)
CARD_KEYS = {"id", "label", "display", "date", "percentile", "history_from", "status", "counts_toward_R", "rule", "detail"}

# Percentile bands that turn a lamp amber before the R component fires.
WARN_CAPE_PCT = 80
WARN_CREDIT_PCT = 35  # BAA-10Y counts below the 20th percentile (complacent credit)
WARN_REAL30_PCT = 75


def _num(x, nd=2, suffix=""):
    return "—" if x is None else f"{x:,.{nd}f}{suffix}"


def _signed_bp(x):
    return "—" if x is None else f"{x:+.0f} bp"


def _card(id, label, display, reading, status, counts, rule, detail=None):
    return {
        "id": id, "label": label, "display": display,
        "date": (reading or {}).get("date"),
        "percentile": (reading or {}).get("percentile"),
        "history_from": (reading or {}).get("history_from"),
        "status": status, "counts_toward_R": counts, "rule": rule, "detail": detail,
    }


def _band(pct, warn_at, counts, below=False):
    if counts:
        return "stressed"
    if pct is None:
        return "neutral"
    return "warning" if (pct <= warn_at if below else pct >= warn_at) else "neutral"


def _toward(change, trigger_bp):
    """Status for a series moving toward an upward-move trigger."""
    if change is None:
        return "neutral"
    if change >= trigger_bp:
        return "stressed"
    return "warning" if change >= trigger_bp / 2 else "neutral"


def build(m: dict, cfg: dict) -> dict:
    rd = m.get("readings")
    if not rd:
        raise ValueError("macro state has no `readings` block (macro_refresh.py writes it)")
    rr, hg = m["restricted_regime"], m["hard_gates"]
    comp = rr["components"]
    ctx = rd.get("context") or {}
    cs = "macro_hard_gates.credit_stress."
    infl = "macro_hard_gates.inflation_duration_shock."

    cape = rd["cape"]
    baa = rd["baa10y_spread"]
    r30 = rd["real_30y"]
    liq = rd["net_liquidity_bn"]
    hy = rd["hy_oas"]
    hy_bp = hy["value"] * 100 if hy.get("value") is not None else None
    hy_abs, hy_widen, hy_floor = (get(cfg, cs + k) for k in
                                  ("hy_oas_bp_absolute", "hy_oas_bp_widening_20d", "hy_oas_bp_widening_floor"))
    hy_chg = hy.get("change_20d_bp")
    if hg["credit_stress"]["active"]:
        hy_status = "stressed"
    elif (hy_bp is not None and hy_bp >= hy_floor) or (hy_chg is not None and hy_chg >= hy_widen / 2):
        hy_status = "warning"
    else:
        hy_status = "neutral"

    def gate_card(id, label, key, rule):
        g = hg[key]
        if g["active"]:
            detail = f"Releases after {get(cfg, f'macro_hard_gates.{key}.release_consecutive_closes')} calm closes; " \
                     f"{g.get('consecutive_release_days', 0)} so far"
        else:
            detail = f"Checked through {g.get('last_observation_date') or g.get('last_checked')}"
        return _card(id, label, "ACTIVE" if g["active"] else "Inactive",
                     {"date": g.get("last_observation_date") or g.get("last_checked")},
                     "stressed" if g["active"] else "neutral", None, rule, detail)

    def rate_card(id, label, reading, trigger_key):
        trig = get(cfg, infl + trigger_key)
        chg = reading.get("change_10d_bp")
        return _card(id, label, _num(reading.get("value"), 2, "%"), reading, _toward(chg, trig), None,
                     f"Inflation-shock gate input: fires when this rises {trig} bp in 10 days (with the other two)",
                     f"10-day change {_signed_bp(chg)}")

    groups = [
        {"name": "Valuation", "cards": [
            _card("cape", "Shiller CAPE", _num(cape.get("value"), 1), cape,
                  _band(cape.get("percentile"), WARN_CAPE_PCT, comp["cape_gt_95pct"]), comp["cape_gt_95pct"],
                  "Counts toward R above the 95th percentile",
                  "Carried forward: every CAPE source was down" if cape.get("carried_forward_on") else None),
            _card("real_30y", "Real 30-year yield", _num(r30.get("value"), 2, "%"), r30,
                  _band(r30.get("percentile"), WARN_REAL30_PCT, comp["real_30y_gt_90pct"]), comp["real_30y_gt_90pct"],
                  "Counts toward R above the 90th percentile"),
        ]},
        {"name": "Credit", "cards": [
            _card("baa10y_spread", "BAA–10Y spread", _num(baa.get("value"), 2, " pts"), baa,
                  _band(baa.get("percentile"), WARN_CREDIT_PCT, comp["hy_oas_lt_20pct"], below=True),
                  comp["hy_oas_lt_20pct"], "Counts toward R below the 20th percentile (credit priced for perfection)"),
            _card("hy_oas", "High-yield OAS", _num(hy_bp, 0, " bp"), hy, hy_status, None,
                  f"Credit-stress gate input: fires at {hy_abs} bp, or +{hy_widen} bp in 20 days above {hy_floor} bp",
                  f"20-day change {_signed_bp(hy_chg)}"),
            gate_card("credit_stress", "Credit-stress gate", "credit_stress",
                      "Hard gate: no new entries while active"),
        ]},
        {"name": "Rates & inflation", "cards": [
            rate_card("nominal_10y", "10-year Treasury", rd["nominal_10y"], "nominal_10y_bp_10d"),
            rate_card("real_10y", "Real 10-year yield", rd["real_10y"], "real_10y_bp_10d"),
            rate_card("breakeven_5y5y", "5y5y breakeven", rd["breakeven_5y5y"], "breakeven_5y5y_bp_10d"),
            gate_card("inflation_duration_shock", "Inflation-shock gate", "inflation_duration_shock",
                      "Hard gate: no new entries while active"),
        ]},
        {"name": "Liquidity", "cards": [
            _card("net_liquidity", "Fed net liquidity",
                  "—" if liq.get("value") is None else f"${liq['value']:,.0f} bn", liq,
                  "stressed" if comp["net_liquidity_contracting"] else "neutral", comp["net_liquidity_contracting"],
                  "Counts toward R when lower than 13 weeks ago (balance sheet − TGA − RRP)",
                  f"13-week change {liq['change_13w_bn']:+,.0f} bn" if liq.get("change_13w_bn") is not None else None),
        ]},
    ]

    context_cards = []
    if "sofr" in ctx:
        context_cards.append(_card("sofr", "SOFR", _num(ctx["sofr"]["value"], 2, "%"), ctx["sofr"], "neutral", None,
                                   "Context only: overnight funding rate"))
    if "bamlc0a0cm" in ctx:
        ig = ctx["bamlc0a0cm"]
        ig_pct = ig.get("percentile")
        context_cards.append(_card("ig_oas", "Investment-grade OAS", _num(ig["value"] * 100, 0, " bp"), ig,
                                   "warning" if ig_pct is not None and ig_pct >= 80 else "neutral", None,
                                   "Context only: big-tech borrowing cost; amber above the 80th percentile"))
    nq = ctx.get("nasdaq100") or {}
    if nq:
        gap, rsi = nq.get("vs_200dma_pct"), nq.get("rsi14")
        gap_status = "neutral" if gap is None or gap >= 0 else ("stressed" if gap <= -10 else "warning")
        rsi_status = "warning" if rsi is not None and (rsi >= 70 or rsi <= 30) else "neutral"
        context_cards += [
            _card("ndx_200d", "Nasdaq-100 vs 200-day", _num(gap, 1, "%") if gap is None or gap < 0 else f"+{gap:.1f}%",
                  nq, gap_status, None, "Context only: amber below the 200-day average, red 10% below",
                  f"Index {_num(nq.get('value'), 0)}"),
            _card("ndx_rsi", "Nasdaq-100 RSI (14)", _num(rsi, 0), nq, rsi_status, None,
                  "Context only: amber above 70 or below 30"),
        ]
    if context_cards:
        groups.append({"name": "Context", "cards": context_cards})

    fresh = m.get("source_freshness") or {}
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": KIND,
        "disclaimer": DISCLAIMER,
        "date": m["last_refreshed"],
        "as_of": rd["baa10y_spread"].get("date") or m.get("as_of"),
        "framework_version": m.get("framework_version"),
        "regime": {
            "R": rr["R"], "max": len(comp), "trigger_R": get(cfg, "restricted_regime.trigger_R"),
            "restricted": rr["restricted"], "score_threshold": rr["score_threshold"],
            "kelly_multiplier": rr["kelly_multiplier"],
        },
        "hard_gate_active": any(g.get("active") for g in hg.values()),
        "sources_ok": bool(fresh.get("ok", True)),
        "groups": groups,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--out", type=Path, default=Path("public-data/macro.json"))
    a = ap.parse_args(argv)
    cfg = load_config(a.data / "state" / "config.yaml")
    m = json.loads((a.data / "state" / "macro-latest.json").read_text())
    try:
        doc = build(m, cfg)
    except (KeyError, ValueError) as e:
        print(f"PUBLISH MACRO FAILED -- nothing written: {e}", file=sys.stderr)
        return 1
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {a.out}: R={doc['regime']['R']}, {sum(len(g['cards']) for g in doc['groups'])} cards")
    return 0


if __name__ == "__main__":
    sys.exit(main())
