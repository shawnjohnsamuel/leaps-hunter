# ADR 0025: Publish the macro readings to a /macro dashboard page

**Status:** accepted (2026-12-09) · **Relates to:** [ADR 0002](0002-two-repo-public-private-boundary.md),
[ADR 0021](0021-pipeline-overhaul-after-50-sessions.md)

## Context

Since 2026-12-09 the data repo's macro-refresh Action writes `readings` (the values behind each
gate) into the private `state/macro-latest.json` and posts a text snapshot to Slack. The user
wanted the same numbers on the Vercel site as a dashboard, styled after Finimize's AI Bubble
Dashboard: a gauge for the headline reading, then columns of cards with status lamps.

Three ways to get the numbers to Vercel were considered:

1. The data repo's Action builds a sanitized file and pushes it to this repo's `public-data/`.
2. The Vercel app reads the private file at request time with a read-only token.
3. Vercel calls FRED and Shiller itself.

The user chose (1). It keeps the boundary one-way and visible: the public file sits in this repo,
where leak-check reads every key. (2) would put a token that can read the whole private repo
into Vercel, and leak-check would never see what the app reads. (3) would need a second copy of
the R math in TypeScript.

## Decision

- `scripts/macro_refresh.py` adds to each reading its percentile, the year that series'
  history starts (`history_from`; FRED keeps only about three years of the ICE BofA spreads),
  and the move over its gate's own window (`change_20d_bp` for HY OAS, `change_10d_bp` for the
  three inflation-shock series, `change_13w_bn` for net liquidity).
- `scripts/publish_macro.py` builds `public-data/macro.json` (`kind: public-macro`) by
  allowlist from `readings`, `restricted_regime` and `hard_gates`. It never reads `breadth`,
  any `note`/`replay_note` text, or `refresh_history_note`. It also decides each card's lamp:
  **stressed** when the reading counts toward R or its gate is active; **warning** when it is
  close (CAPE ≥ 80th pct, BAA–10Y ≤ 35th, real 30y ≥ 75th, a gate input half-way to its
  trigger, IG OAS ≥ 80th pct, Nasdaq-100 below its 200-day average or RSI outside 30–70);
  otherwise **neutral**.
- The macro-refresh Action runs the publisher after each refresh and pushes the file to this
  repo's `main` when it changed, using a fine-grained token (`PUBLIC_REPO_TOKEN`, Contents
  read/write on this repo only). Without the secret it skips the push. Vercel redeploys on
  that push.
- leak-check validates the file's top-level, regime and card keys against their own
  allowlists.
- The page is `app/app/macro/page.tsx`, prerendered from the file at build time like the
  rest of the site.

## Consequences

- About one bot commit a weekday on this repo's `main` (the file only changes when the
  readings do, and its `date` changes once a day).
- The lamp rules live in Python next to the engine config they read. Changing a threshold in
  the config changes the page at the next refresh.
- The daily-screen feed (`public-data/daily/`) has not been published since 2026-09-04: no
  automation writes it. The same token can fix that later, in its own change.

## Addendum (2026-12-11): plain language for retail readers

The first version spoke the framework's own language (R, Kelly ×0.125, OAS, 5y5y), and one card
read backwards to most people: the BAA–10Y spread lights red when it is *low*, because a low
premium means complacent lenders. The publisher now also writes:

- `headline`: one sentence naming the warning signs that are on and what that does to the
  screener, built from the R components, the hard gates and the config's normal/restricted
  Kelly ratio (restricted is half the normal size, not an eighth).
- On each card, a plain `label` with the market's name moved to `technical`, and `why`: what
  the reading means, worded for its current lamp.
- In `regime`, `score_threshold_normal` and `size_vs_normal`, so the page can say "80+
  (normally 75+), at half its usual size".

The page shows percentiles as "Higher than 98% of readings since 1881", gives each card's data
date, puts the rule behind a "How it's judged" toggle, and labels the gauge Calm / Cautious /
Restricted. The wording describes what the screener does, not what a reader should do.
leak-check's allowlists include the new keys. The web types mark them optional, so a file
written by the earlier publisher still renders.

## Addendum 2 (2026-12-12): history, weekly change, phone layout

- **History.** `macro.json` now carries `history`, one `{date, R}` per refresh day (up to 800).
  The private state keeps only the latest reading, so `publish_macro.py` carries the list
  forward from the previous public file at `--out` (the Action's fresh clone of `main`).
  Days before that come from `public-data/macro-history-seed.json`, written once by
  `scripts/seed_macro_history.py` from the data repo's git log of `state/macro-latest.json`
  (only the date and R leave it; R is already public). It starts on 2026-09-03. The seed is a
  separate file because the bot rewrites `macro.json` several times a day, and a PR touching it
  would conflict.
- **Week-ago readings.** `macro_refresh.py` stores `week_ago` (value and date) on each
  reading: the last observation at least 7 days before the latest one, or none if that is
  more than 4 days older still, so monthly CAPE and data gaps get no arrow. Each card's `week`
  is the change in its own units, and `regime.R_week_ago` comes from the history.
- **Phones.** Under 640px the cards become one row each (lamp, label, value, weekly arrow),
  and a tap opens the full text. "How to read it" is collapsed there. The page went from about
  5,000px tall to about 2,900px on a 375px screen.

Arrows are grey: whether up is bad depends on the reading, and the lamp already says that.
leak-check allowlists `history` (entries exactly `{date, R}`), `week` (`dir`, `text`, `since`)
and the seed file's kind, `public-macro-history`.
