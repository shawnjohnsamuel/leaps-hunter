"""Deterministic macro-refresh (ADR 0021): the `macro-refresh` skill's steps 1,
1a, 2 and 3 as one script, so they can run unattended in a GitHub Action
instead of a desktop Claude session.

Why a script: every number this job produces already comes from an engine
function, and the job has no judgment calls. Run as a desktop scheduled task it
stalled on permission prompts (the 2026-10-18 and 2026-10-25 runs stopped at
their first command and wrote nothing), which left daily-screen 16 days stale
and halted it on 2026-10-27/28. GitHub's runners are not behind the cloud-routine
egress block (ADR 0014), so FRED, multpl.com and Alpha Vantage are reachable.

Usage (from the public repo's root):
    python -m scripts.macro_refresh --data /path/to/leaps-hunter-data [--today YYYY-MM-DD] [--skip-ntm]

Reads ALPHA_VANTAGE_API_KEY from the environment; without it, NTM is skipped
and every cached `ntm` field is left as it is. Writes only
state/macro-latest.json (never `hard_gates.equity_deleveraging` or `breadth`,
which daily-screen owns) and the `ntm` field of each state/watchlist.json name.
Exits non-zero, writing nothing, if any FRED fetch fails: a stale number must
never be written back as a fresh one. CAPE is the exception (2026-12-09): it is
a monthly series with three sources (multpl.com, then two mirrors of Shiller's
own CSV), and if all three are down the last computed cape_gt_95pct is carried
forward with its old observation date, which `stale_sources` then ages on
CAPE's own 45-day limit. Before this, multpl.com's outage alone froze the whole
refresh from 2026-11-24 and halted daily-screen on 2026-12-07/08/09.

Also writes `readings` (the actual values and percentiles behind each gate, plus
a few informational context series) and, with --summary-out, a plain-language
Slack summary on the first refresh of each day or whenever R changes.
Committing and posting are the caller's job.

Step 1b (the NYSE breadth universe from Massive) is not here: Massive is a
desktop extension. That list moves a handful of names a month and is only read
when breadth is needed, so the desktop skill refreshes it occasionally.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import asdict
from datetime import date, timedelta
from pathlib import Path

from engine import macro, sources
from engine.config import get, load_config

FRED_SERIES = ["BAMLH0A0HYM2", "BAA10Y", "DFII10", "DGS10", "T5YIFR", "DFII30", "WALCL", "WTREGEN", "RRPONTSYD"]

# Informational only (2026-12-09, from reviewing Finimize's AI-bubble dashboard):
# no gate reads these, and a failed fetch just leaves them out. SOFR is
# overnight funding stress, BAMLC0A0CM investment-grade credit spreads (the
# hyperscalers' borrowing cost), NASDAQ100 the AI-heavy index's trend and RSI.
CONTEXT_SERIES = ["SOFR", "BAMLC0A0CM", "NASDAQ100"]


def _fetch(fn, *args, attempts: int = 4):
    for i in range(attempts):
        try:
            series = fn(*args)
            if series:
                return series
            err = "empty series"
        except Exception as e:  # network errors surface as several exception types
            err = f"{type(e).__name__}: {e}"
        # FRED returns brief 404s/timeouts (RRPONTSYD 404'd three times inside
        # 12 seconds on 2026-12-10, then answered), so back off 5/20/45s.
        if i < attempts - 1:
            time.sleep(5 * (i + 1) ** 2)
    raise RuntimeError(f"{fn.__name__}{args}: {err}")


def _pct(history: list[float], value: float) -> float:
    return round(macro.percentile_rank(history, value), 1)


def _rsi(closes: list[float], period: int = 14) -> float | None:
    """Wilder's RSI on daily closes, or None without enough history."""
    if len(closes) <= period:
        return None
    gains = [max(b - a, 0.0) for a, b in zip(closes, closes[1:])]
    losses = [max(a - b, 0.0) for a, b in zip(closes, closes[1:])]
    avg_g, avg_l = sum(gains[:period]) / period, sum(losses[:period]) / period
    for g, l in zip(gains[period:], losses[period:]):
        avg_g = (avg_g * (period - 1) + g) / period
        avg_l = (avg_l * (period - 1) + l) / period
    return 100.0 if avg_l == 0 else round(100 - 100 / (1 + avg_g / avg_l), 1)


def _week_ago_index(series, days: int = 7, slack: int = 4) -> int | None:
    """Index of the last observation on or before (latest date - days), for the
    page's "vs a week earlier" arrows. None when that observation is more than
    `slack` days older still: a monthly series (CAPE) has no week-ago reading,
    and a gap in the data should not pass for one."""
    if not series:
        return None
    target = date.fromisoformat(series[-1][0][:10]) - timedelta(days=days)
    for i in range(len(series) - 1, -1, -1):
        d = date.fromisoformat(series[i][0][:10])
        if d <= target:
            return i if (target - d).days <= slack else None
    return None


def _week_ago(series, scale: float = 1.0) -> dict | None:
    i = _week_ago_index(series)
    return None if i is None else {"value": round(series[i][1] * scale, 4), "date": series[i][0]}


def _ndx_stats(closes: list[float]) -> tuple[float | None, float | None]:
    sma200 = sum(closes[-200:]) / 200 if len(closes) >= 200 else None
    gap = round((closes[-1] / sma200 - 1) * 100, 2) if sma200 else None
    return gap, _rsi(closes[-300:])


def _context_readings() -> tuple[dict, list[str]]:
    out, errors = {}, []
    for sid in CONTEXT_SERIES:
        try:
            series = _fetch(sources.fetch_fred_series, sid, attempts=2)
        except RuntimeError as e:
            errors.append(str(e))
            continue
        d, v = series[-1]
        if sid == "NASDAQ100":
            closes = [x for _, x in series]
            gap, rsi = _ndx_stats(closes)
            i = _week_ago_index(series)
            if i is not None:
                gap_then, rsi_then = _ndx_stats(closes[: i + 1])
                week = {"value": series[i][1], "date": series[i][0],
                        "vs_200dma_pct": gap_then, "rsi14": rsi_then}
            else:
                week = None
            out["nasdaq100"] = {"value": v, "date": d, "vs_200dma_pct": gap, "rsi14": rsi,
                                "week_ago": week}
        else:
            out[sid.lower()] = {"value": v, "date": d, "percentile": _pct([x for _, x in series], v),
                                "history_from": series[0][0], "week_ago": _week_ago(series)}
    return out, errors


def _dump(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n")


def _advance(gate: dict, rows, cfg_key: str, cfg: dict, today: str, label: str) -> tuple[dict, int]:
    cursor = gate.get("last_observation_date")
    if not cursor:
        raise RuntimeError(f"{label}: last_observation_date missing; refusing to guess a start date (ADR 0017)")
    prev = macro.HardGateState(gate["active"], gate.get("consecutive_release_days", 0))
    state, new_cursor, steps = macro.advance_hard_gate(
        prev, rows, after=cursor, release_streak_required=get(cfg, cfg_key))
    latest = sorted(rows)[-1]
    gate = dict(gate)
    gate.update({
        "active": state.active,
        "consecutive_release_days": state.consecutive_release_days,
        "last_checked": today,
        "last_observation_date": new_cursor,
        "trigger_fired_today": latest[1],
        "release_condition_met_today": latest[2],
        "replay_note": (f"ADR 0017: stepped once per trading-day close after last_observation_date. "
                        f"{today} run (scripts/macro_refresh.py): replayed {steps} close(s) from cursor "
                        f"{cursor} to {new_cursor}; {'ACTIVE' if state.active else 'inactive'}/"
                        f"{state.consecutive_release_days} at end."),
    })
    return gate, steps


def refresh_macro(data: Path, cfg: dict, today: str) -> tuple[dict, list[str]]:
    path = data / "state" / "macro-latest.json"
    m = json.loads(path.read_text())

    fred = {sid: _fetch(sources.fetch_fred_series, sid) for sid in FRED_SERIES}
    prev_components = (m.get("restricted_regime") or {}).get("components") or {}
    prev_cape_date = ((m.get("source_freshness") or {}).get("latest_observation_by_series") or {}).get("CAPE")
    try:
        cape, cape_source, cape_skipped = sources.fetch_cape_series_with_source()
        cape_values = [v for _, v in cape]
        cape_reading = {"value": cape[-1][1], "date": cape[-1][0],
                        "percentile": _pct(cape_values, cape[-1][1]), "history_from": cape[0][0],
                        "source": cape_source}
        cape_override, cape_date = None, cape[-1][0]
        cape_line = f"CAPE {cape[-1][1]} from {cape_source}" + (
            f" (fell back: {'; '.join(cape_skipped)})" if cape_skipped else "")
    except RuntimeError as e:
        if "cape_gt_95pct" not in prev_components or not prev_cape_date:
            raise RuntimeError(f"{e}; and no earlier CAPE reading to carry forward")
        cape, cape_values = [(prev_cape_date, float("nan"))], []
        cape_reading = {**((m.get("readings") or {}).get("cape") or {}),
                        "carried_forward_on": today, "error": str(e)}
        cape_override, cape_date = prev_components["cape_gt_95pct"], prev_cape_date
        cape_line = f"CAPE CARRIED FORWARD from {prev_cape_date} ({e})"

    credit, credit_steps = _advance(
        m["hard_gates"]["credit_stress"], macro.credit_stress_daily(fred["BAMLH0A0HYM2"], cfg),
        "macro_hard_gates.credit_stress.release_consecutive_closes", cfg, today, "credit_stress")
    infl, infl_steps = _advance(
        m["hard_gates"]["inflation_duration_shock"],
        macro.inflation_shock_daily(fred["DFII10"], fred["DGS10"], fred["T5YIFR"], cfg),
        "macro_hard_gates.inflation_duration_shock.release_consecutive_closes", cfg, today,
        "inflation_duration_shock")

    liquidity = macro.net_liquidity_series(fred["WALCL"], fred["WTREGEN"], fred["RRPONTSYD"])
    rr = macro.compute_restricted_regime(
        cfg,
        cape_now=cape[-1][1], cape_history=cape_values, cape_gt_95pct=cape_override,
        credit_now=fred["BAA10Y"][-1][1], credit_history=[v for _, v in fred["BAA10Y"]],
        real30_now=fred["DFII30"][-1][1], real30_history=[v for _, v in fred["DFII30"]],
        liquidity_contracting=macro.net_liquidity_contracting(liquidity),
    )

    latest = {sid: s[-1][0] for sid, s in fred.items()}
    latest["CAPE"] = cape_date
    lag = macro.stale_sources(latest, today, cfg)
    as_of = min(latest.values())

    prev_r = m.get("restricted_regime", {}).get("R")
    prev_refreshed = m.get("last_refreshed")
    m["as_of"] = as_of
    m["last_refreshed"] = today
    m["run_type"] = "macro_refresh"
    m["hard_gates"]["credit_stress"] = credit
    m["hard_gates"]["inflation_duration_shock"] = infl
    m["restricted_regime"] = {
        "R": rr.R, "components": rr.components, "restricted": rr.restricted,
        "score_threshold": rr.score_threshold, "kelly_multiplier": rr.kelly_multiplier, "as_of": as_of,
    }
    m["source_freshness"] = {
        "checked_on": today,
        "basis": "ADR 0018: engine.macro.stale_sources against config macro_staleness.source_cadence / max_source_lag_days",
        "latest_observation_by_series": latest,
        "stale": [list(s) for s in lag.stale],
        "unconfigured": lag.unconfigured,
        "ok": lag.ok,
    }
    def _last(sid):
        d, v = fred[sid][-1]
        return {"value": v, "date": d}

    def _ranked(sid):
        return {**_last(sid), "percentile": _pct([v for _, v in fred[sid]], fred[sid][-1][1]),
                "history_from": fred[sid][0][0], "week_ago": _week_ago(fred[sid])}

    def _moved(sid, lookback):
        # The gates' own windows: HY OAS over 20 observations, the three
        # inflation-shock series over 10, each within its own series.
        s = fred[sid]
        bp = round((s[-1][1] - s[-1 - lookback][1]) * 100, 1) if len(s) > lookback else None
        return {**_ranked(sid), f"change_{lookback}d_bp": bp}

    liq_now, liq_then = liquidity[-1][1], (liquidity[-14][1] if len(liquidity) > 13 else None)
    context, context_errors = _context_readings()
    m["readings"] = {
        "note": ("Values behind each gate, written by scripts/macro_refresh.py. Percentiles are "
                 "against each series' full FRED/Shiller history, which starts at history_from (FRED "
                 "caps the ICE BofA spreads at about 3 years). change_Nd_bp is the move over "
                 "the gate's own window in basis points. week_ago is the observation about a "
                 "week before the latest (none for monthly CAPE). `context` is informational: "
                 "no gate reads it."),
        "cape": cape_reading,
        "baa10y_spread": _ranked("BAA10Y"),
        "real_30y": _ranked("DFII30"),
        "hy_oas": _moved("BAMLH0A0HYM2", 20),
        "real_10y": _moved("DFII10", 10),
        "nominal_10y": _moved("DGS10", 10),
        "breakeven_5y5y": _moved("T5YIFR", 10),
        "net_liquidity_bn": {"value": round(liq_now / 1000, 1), "date": liquidity[-1][0],
                             "percentile": _pct([v for _, v in liquidity], liq_now),
                             "history_from": liquidity[0][0],
                             "change_13w_bn": round((liq_now - liq_then) / 1000, 1) if liq_then else None,
                             "week_ago": _week_ago(liquidity, scale=1 / 1000),
                             "contracting": rr.components["net_liquidity_contracting"]},
        "context": context,
    }
    lines = [
        f"R={rr.R} ({'RESTRICTED' if rr.restricted else 'normal'}, threshold {rr.score_threshold}, "
        f"kelly {rr.kelly_multiplier}x){'' if prev_r == rr.R else f' -- CHANGED from {prev_r}'}",
        f"credit_stress replayed {credit_steps} close(s) to {credit['last_observation_date']}, "
        f"{'ACTIVE' if credit['active'] else 'inactive'}",
        f"inflation_duration_shock replayed {infl_steps} close(s) to {infl['last_observation_date']}, "
        f"{'ACTIVE' if infl['active'] else 'inactive'}",
        "source freshness: " + ("ok" if lag.ok else f"STALE {lag.stale} UNCONFIGURED {lag.unconfigured}"),
        cape_line,
    ] + ([f"context skipped: {'; '.join(context_errors)}"] if context_errors else [])
    m["refresh_history_note"] = (
        f"{today} macro-refresh by scripts/macro_refresh.py (GitHub Action, ADR 0021): fetched all nine "
        f"FRED series and Shiller CAPE. " + "; ".join(lines) + ". Did not touch "
        "hard_gates.equity_deleveraging or breadth (daily-screen's, ADRs 0015/0016)."
    )
    _dump(path, m)
    m["_post_summary"] = prev_refreshed != today or prev_r != rr.R
    return m, lines


def _fmt(x, nd=2):
    return "n/a" if x is None else f"{x:,.{nd}f}"


def slack_summary(m: dict) -> str:
    """The day's macro state in plain words, for Slack and for any Claude chat
    that reads the channel: what each number is, and whether it counts."""
    rr, rd, hg = m["restricted_regime"], m["readings"], m["hard_gates"]
    c = rr["components"]
    tick = lambda on: "counts toward R" if on else "does not count"
    cape = rd["cape"]
    cape_txt = (f"CAPE *{_fmt(cape.get('value'), 1)}* ({_fmt(cape.get('percentile'), 0)}th pct, "
                f"{cape.get('source', '?')}, {cape.get('date', '?')})")
    if cape.get("carried_forward_on"):
        cape_txt = f"CAPE *carried forward* from {m['source_freshness']['latest_observation_by_series'].get('CAPE')} (all sources down)"
    ctx = rd.get("context") or {}
    nq = ctx.get("nasdaq100") or {}
    ctx_bits = []
    if "sofr" in ctx:
        ctx_bits.append(f"SOFR {_fmt(ctx['sofr']['value'])}%")
    if "bamlc0a0cm" in ctx:
        ctx_bits.append(f"IG spread {_fmt(ctx['bamlc0a0cm']['value'])}")
    if nq:
        ctx_bits.append(f"Nasdaq-100 {_fmt(nq.get('vs_200dma_pct'), 1)}% vs 200d, RSI {_fmt(nq.get('rsi14'), 0)}")
    fresh = m["source_freshness"]
    gate = lambda g: "ACTIVE" if hg[g]["active"] else "inactive"
    return "\n".join([
        f"*Macro snapshot {m['last_refreshed']}* (daily series through {rd['baa10y_spread']['date']})",
        f"• Regime *R={rr['R']}/4* → {'*RESTRICTED*' if rr['restricted'] else 'normal'}: "
        f"entries need score ≥{rr['score_threshold']}, Kelly ×{rr['kelly_multiplier']}",
        f"• Valuation: {cape_txt} — {tick(c['cape_gt_95pct'])} (>95th pct)",
        f"• Credit: BAA–10Y spread {_fmt(rd['baa10y_spread']['value'])} "
        f"({_fmt(rd['baa10y_spread']['percentile'], 0)}th pct) — {tick(c['hy_oas_lt_20pct'])} (<20th pct = complacent); "
        f"HY OAS {_fmt(rd['hy_oas']['value'])}, credit-stress gate {gate('credit_stress')}",
        f"• Rates: real 30y {_fmt(rd['real_30y']['value'])}% ({_fmt(rd['real_30y']['percentile'], 0)}th pct) — "
        f"{tick(c['real_30y_gt_90pct'])} (>90th pct); 10y {_fmt(rd['nominal_10y']['value'])}%, "
        f"5y5y breakeven {_fmt(rd['breakeven_5y5y']['value'])}%, inflation-shock gate {gate('inflation_duration_shock')}",
        f"• Liquidity: Fed net liquidity ${_fmt(rd['net_liquidity_bn']['value'], 0)}bn — "
        f"{'contracting, counts toward R' if c['net_liquidity_contracting'] else 'not contracting'}",
        *( [f"• Context (no gate): {' · '.join(ctx_bits)}"] if ctx_bits else [] ),
        "• Sources: " + ("all fresh" if fresh["ok"] else f"STALE {fresh['stale']}"),
    ])


def refresh_ntm(data: Path, today: str, api_key: str) -> list[str]:
    path = data / "state" / "watchlist.json"
    w = json.loads(path.read_text())
    refreshed, kept = [], []
    as_of = date.fromisoformat(today)
    todo = [n for n in w["names"] if (n.get("ntm") or {}).get("as_of") != today]
    if not todo:
        return [f"NTM already refreshed today for all {len(w['names'])}"]
    for i, name in enumerate(todo):
        if i:
            time.sleep(1.5)
        try:
            payload = sources.fetch_av_earnings_estimates(name["ticker"], api_key)
        except Exception as e:
            kept.append(f"{name['ticker']} (fetch error {type(e).__name__})")
            continue
        if "Information" in payload or "Note" in payload:
            # Rate limit: stop calling; every remaining name keeps its cached value.
            kept += [n["ticker"] + " (rate-limited)" for n in todo[i:]]
            break
        result = sources.compute_ntm_eps_revision(payload, as_of)
        if result.available or not (name.get("ntm") or {}).get("available"):
            name["ntm"] = {**asdict(result), "as_of": today}
            refreshed.append(name["ticker"])
        else:
            kept.append(f"{name['ticker']} (new result unavailable: {result.reason}; kept cached)")
    _dump(path, w)
    return [f"NTM refreshed {len(refreshed)}/{len(w['names'])}"] + ([f"kept cached: {', '.join(kept)}"] if kept else [])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--today", default=date.today().isoformat())
    ap.add_argument("--skip-ntm", action="store_true")
    ap.add_argument("--summary-out", type=Path,
                    help="write a Slack summary here on the day's first refresh or when R changes")
    a = ap.parse_args(argv)
    cfg = load_config(a.data / "state" / "config.yaml")
    try:
        m, lines = refresh_macro(a.data, cfg, a.today)
    except RuntimeError as e:
        print(f"MACRO REFRESH FAILED -- nothing written: {e}", file=sys.stderr)
        return 1
    key = os.environ.get("ALPHA_VANTAGE_API_KEY")
    if a.skip_ntm:
        lines.append("NTM skipped (--skip-ntm)")
    elif not key:
        lines.append("NTM skipped: ALPHA_VANTAGE_API_KEY not set; cached values kept")
    else:
        lines += refresh_ntm(a.data, a.today, key)
    summary = f"macro-refresh {a.today}: " + "; ".join(lines)
    print(summary)
    if a.summary_out and m.pop("_post_summary", False):
        a.summary_out.write_text(slack_summary(m) + "\n")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        Path(os.environ["GITHUB_STEP_SUMMARY"]).write_text(summary + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
