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
CARD_KEYS = {"id", "label", "technical", "display", "date", "percentile", "history_from", "status",
             "counts_toward_R", "why", "rule", "detail"}

# Percentile bands that turn a lamp amber before the R component fires.
WARN_CAPE_PCT = 80
WARN_CREDIT_PCT = 35  # BAA-10Y counts below the 20th percentile (complacent credit)
WARN_REAL30_PCT = 75

# The four R components in plain words, for the headline (ADR 0025 addendum).
SIGN_WORDS = {
    "cape_gt_95pct": "stocks are expensive",
    "hy_oas_lt_20pct": "lenders are pricing in very little risk",
    "real_30y_gt_90pct": "long-term interest rates after inflation are high",
    "net_liquidity_contracting": "the Fed is draining money from markets",
}
NUMBER_WORDS = ["None", "One", "Two", "Three", "Four", "Five"]


def _num(x, nd=2, suffix=""):
    return "—" if x is None else f"{x:,.{nd}f}{suffix}"


def _signed_bp(x):
    return "—" if x is None else f"{x:+.0f} bp"


def _card(id, label, technical, display, reading, status, counts, why, rule, detail=None):
    return {
        "id": id, "label": label, "technical": technical, "display": display,
        "date": (reading or {}).get("date"),
        "percentile": (reading or {}).get("percentile"),
        "history_from": (reading or {}).get("history_from"),
        "status": status, "counts_toward_R": counts, "why": why, "rule": rule, "detail": detail,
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


def _join(parts):
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + ("," if len(parts) > 2 else "") + " and " + parts[-1]


def _word(n: int) -> str:
    return NUMBER_WORDS[n] if 0 <= n < len(NUMBER_WORDS) else str(n)


def _size_words(ratio) -> str:
    named = {0.5: "half its usual size", 0.25: "a quarter of its usual size", 0.75: "three-quarters of its usual size"}
    if ratio is None:
        return "a smaller size"
    return named.get(round(ratio, 3), f"{ratio:.0%} of its usual size")


def headline(comp: dict, R: int, trigger_R: int, restricted: bool, gate_active: bool, size_ratio=0.5) -> str:
    on = [SIGN_WORDS[k] for k, v in comp.items() if v and k in SIGN_WORDS]
    total = _word(len(comp)).lower()
    if not on:
        first = f"None of the {total} warning signs the screener tracks are on."
    else:
        first = f"{_word(R)} of the {total} warning signs are on: {_join(on)}."
    if gate_active:
        mode = "An emergency brake is also on, so the screener is making no new picks at all."
    elif restricted:
        mode = "That puts the screener in restricted mode: it only takes its strongest setups, at " + _size_words(size_ratio) + "."
    elif R == trigger_R - 1:
        mode = "One more would put the screener in restricted mode. For now it runs normally."
    else:
        mode = "The screener runs normally."
    return f"{first} {mode}"


def build(m: dict, cfg: dict) -> dict:
    rd = m.get("readings")
    if not rd:
        raise ValueError("macro state has no `readings` block (macro_refresh.py writes it)")
    rr, hg = m["restricted_regime"], m["hard_gates"]
    comp = rr["components"]
    ctx = rd.get("context") or {}
    cs = "macro_hard_gates.credit_stress."
    infl = "macro_hard_gates.inflation_duration_shock."
    trigger_R = get(cfg, "restricted_regime.trigger_R")
    gate_active = any(g.get("active") for g in hg.values())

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

    def gate_card(id, label, key, why_on, why_off):
        g = hg[key]
        if g["active"]:
            detail = f"Releases after {get(cfg, f'macro_hard_gates.{key}.release_consecutive_closes')} calm days; " \
                     f"{g.get('consecutive_release_days', 0)} so far"
        else:
            detail = None
        return _card(id, label, "Hard gate", "ON" if g["active"] else "Off",
                     {"date": g.get("last_observation_date") or g.get("last_checked")},
                     "stressed" if g["active"] else "neutral", None,
                     why_on if g["active"] else why_off,
                     "While on, the screener makes no new picks at all", detail)

    def rate_card(id, label, technical, subject, reading, trigger_key):
        trig = get(cfg, infl + trigger_key)
        chg = reading.get("change_10d_bp")
        status = _toward(chg, trig)
        why = {
            "stressed": f"{subject} jumped sharply in the past two weeks: part of the pattern the inflation-shock brake watches for.",
            "warning": f"{subject} has climbed quickly in the past two weeks.",
            "neutral": f"No sharp move in {subject[0].lower() + subject[1:]} in the past two weeks.",
        }[status]
        return _card(id, label, technical, _num(reading.get("value"), 2, "%"), reading, status, None, why,
                     f"Inflation-shock brake input: trips when this rises {trig} bp in 10 days, together with the other two",
                     f"10-day change {_signed_bp(chg)}")

    cape_status = _band(cape.get("percentile"), WARN_CAPE_PCT, comp["cape_gt_95pct"])
    r30_status = _band(r30.get("percentile"), WARN_REAL30_PCT, comp["real_30y_gt_90pct"])
    baa_status = _band(baa.get("percentile"), WARN_CREDIT_PCT, comp["hy_oas_lt_20pct"], below=True)
    groups = [
        {"name": "Valuation", "cards": [
            _card("cape", "Stock valuation", "Shiller CAPE · monthly", _num(cape.get("value"), 1), cape,
                  cape_status, comp["cape_gt_95pct"], {
                      "stressed": "Stocks are expensive against a decade of earnings. Historically that has meant lower returns over the following years.",
                      "warning": "Stocks are pricier than usual against a decade of earnings.",
                      "neutral": "Stocks are not unusually expensive against a decade of earnings.",
                  }[cape_status],
                  "A warning sign when above 95% of its history",
                  "Carried forward: every CAPE source was down" if cape.get("carried_forward_on") else None),
            _card("real_30y", "Long-term rate after inflation", "Real 30-year yield (TIPS)",
                  _num(r30.get("value"), 2, "%"), r30, r30_status, comp["real_30y_gt_90pct"], {
                      "stressed": "Borrowing for the long term costs more after inflation than almost ever. That weighs on what investors will pay for future growth.",
                      "warning": "Long-term borrowing costs after inflation are high by historical standards.",
                      "neutral": "Long-term borrowing costs after inflation are around normal.",
                  }[r30_status],
                  "A warning sign when above 90% of its history"),
        ]},
        {"name": "Credit", "cards": [
            _card("baa10y_spread", "Corporate credit premium", "BAA–10Y spread",
                  _num(baa.get("value"), 2, " pts"), baa, baa_status, comp["hy_oas_lt_20pct"], {
                      "stressed": "Lenders ask very little extra to lend to riskier companies. A low number here means complacency, so there is little cushion if things turn.",
                      "warning": "Lenders are asking less than usual to lend to riskier companies.",
                      "neutral": "Lenders are charging a normal premium for corporate risk.",
                  }[baa_status],
                  "A warning sign when below 20% of its history: credit priced for perfection"),
            _card("hy_oas", "Junk-bond risk premium", "High-yield OAS", _num(hy_bp, 0, " bp"), hy, hy_status, None, {
                      "stressed": "Junk-bond premiums have jumped to stress levels, and the credit-stress brake is on.",
                      "warning": "Junk-bond premiums are widening: an early sign lenders are getting nervous.",
                      "neutral": "Junk-bond premiums are calm, with no sign of credit stress.",
                  }[hy_status],
                  f"Credit-stress brake input: trips at {hy_abs} bp, or on a {hy_widen} bp jump in 20 days above {hy_floor} bp",
                  f"20-day change {_signed_bp(hy_chg)}"),
            gate_card("credit_stress", "Credit-stress brake", "credit_stress",
                      "Credit markets are under stress, so the screener makes no new picks until they calm down.",
                      "Credit markets are not stressed enough to stop new picks."),
        ]},
        {"name": "Rates & inflation", "cards": [
            rate_card("nominal_10y", "10-year interest rate", "10-year Treasury yield", "The 10-year rate",
                      rd["nominal_10y"], "nominal_10y_bp_10d"),
            rate_card("real_10y", "10-year rate after inflation", "Real 10-year yield (TIPS)", "The after-inflation rate",
                      rd["real_10y"], "real_10y_bp_10d"),
            rate_card("breakeven_5y5y", "Long-term inflation expectations", "5y5y breakeven",
                      "Expected inflation", rd["breakeven_5y5y"], "breakeven_5y5y_bp_10d"),
            gate_card("inflation_duration_shock", "Inflation-shock brake", "inflation_duration_shock",
                      "Rates and inflation expectations jumped together, so the screener makes no new picks until they settle.",
                      "Rates and inflation expectations are not jumping together."),
        ]},
        {"name": "Liquidity", "cards": [
            _card("net_liquidity", "Fed liquidity", "Fed balance sheet − TGA − reverse repo",
                  "—" if liq.get("value") is None else f"${liq['value']:,.0f} bn", liq,
                  "stressed" if comp["net_liquidity_contracting"] else "neutral", comp["net_liquidity_contracting"],
                  "The Fed is draining money from the financial system compared with three months ago. That tends to weigh on stocks."
                  if comp["net_liquidity_contracting"] else
                  "The Fed is not draining money from the financial system compared with three months ago.",
                  "A warning sign when lower than 13 weeks ago",
                  f"13-week change {liq['change_13w_bn']:+,.0f} bn" if liq.get("change_13w_bn") is not None else None),
        ]},
    ]

    context_cards = []
    if "sofr" in ctx:
        context_cards.append(_card("sofr", "Overnight bank lending rate", "SOFR", _num(ctx["sofr"]["value"], 2, "%"),
                                   ctx["sofr"], "neutral", None,
                                   "What banks pay to borrow overnight, roughly where the Fed has set rates.",
                                   "Background only: never lights amber or red"))
    if "bamlc0a0cm" in ctx:
        ig = ctx["bamlc0a0cm"]
        ig_pct = ig.get("percentile")
        ig_status = "warning" if ig_pct is not None and ig_pct >= 80 else "neutral"
        context_cards.append(_card("ig_oas", "Big-company borrowing premium", "Investment-grade OAS",
                                   _num(ig["value"] * 100, 0, " bp"), ig, ig_status, None,
                                   "Borrowing costs for big, financially strong companies, the tech giants among them, are higher than usual."
                                   if ig_status == "warning" else
                                   "Borrowing costs for big, financially strong companies, the tech giants among them, are calm.",
                                   "Background only: amber above 80% of its last three years"))
    nq = ctx.get("nasdaq100") or {}
    if nq:
        gap, rsi = nq.get("vs_200dma_pct"), nq.get("rsi14")
        gap_status = "neutral" if gap is None or gap >= 0 else ("stressed" if gap <= -10 else "warning")
        rsi_status = "warning" if rsi is not None and (rsi >= 70 or rsi <= 30) else "neutral"
        if rsi is not None and rsi >= 70:
            rsi_why = "Short-term buying looks overheated."
        elif rsi is not None and rsi <= 30:
            rsi_why = "Short-term selling looks overdone."
        else:
            rsi_why = "Short-term momentum is neither overheated nor washed out."
        context_cards += [
            _card("ndx_200d", "Tech stocks' trend", "Nasdaq-100 vs its 200-day average",
                  _num(gap, 1, "%") if gap is None or gap < 0 else f"+{gap:.1f}%", nq, gap_status, None, {
                      "stressed": "Tech stocks are in a clear downtrend, more than 10% below their 200-day average.",
                      "warning": "Tech stocks are below their 200-day average, a sign the uptrend has weakened.",
                      "neutral": "Tech stocks are above their 200-day average: the uptrend is intact.",
                  }[gap_status],
                  "Background only: amber below the 200-day average, red 10% below",
                  f"Index {_num(nq.get('value'), 0)}"),
            _card("ndx_rsi", "Tech stocks' momentum", "Nasdaq-100 RSI (14 days)", _num(rsi, 0), nq, rsi_status, None,
                  rsi_why, "Background only: amber above 70 (overbought) or below 30 (oversold)"),
        ]
    if context_cards:
        groups.append({"name": "Background", "cards": context_cards})

    fresh = m.get("source_freshness") or {}
    normal_kelly = get(cfg, "restricted_regime.kelly_multiplier_normal")
    size_ratio = round(rr["kelly_multiplier"] / normal_kelly, 3) if normal_kelly else None
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": KIND,
        "disclaimer": DISCLAIMER,
        "date": m["last_refreshed"],
        "as_of": rd["baa10y_spread"].get("date") or m.get("as_of"),
        "framework_version": m.get("framework_version"),
        "headline": headline(comp, rr["R"], trigger_R, rr["restricted"], gate_active, size_ratio),
        "regime": {
            "R": rr["R"], "max": len(comp), "trigger_R": trigger_R,
            "restricted": rr["restricted"], "score_threshold": rr["score_threshold"],
            "score_threshold_normal": get(cfg, "restricted_regime.score_threshold_normal"),
            "kelly_multiplier": rr["kelly_multiplier"],
            "size_vs_normal": size_ratio,
        },
        "hard_gate_active": gate_active,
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
