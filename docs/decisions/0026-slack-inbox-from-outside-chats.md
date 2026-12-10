# ADR 0026: An inbox in Slack for leads from outside chats

**Status:** accepted (2026-12-10) · **Amends:** weekly-review (new §9), daily-screen (inbox risk
notes before step 2) · **Relates to:** [ADR 0021](0021-pipeline-overhaul-after-50-sessions.md)

## Context

The user also works in a claude.ai Project ("Stocks & Crypto") that can't see either repo. It
reads this system's output from Slack: the macro snapshot in #leaps-hunter and the daily and
weekly write-ups in the user's DM to themselves. Things found there didn't come back. Evidence on
a watchlist name, a ticker worth screening or a new risk stayed in that chat, and the chat kept
re-fetching macro data the system already had.

## Decision

- Leads come back as Slack messages in #leaps-hunter: `INBOX [evidence|candidate|risk|idea]
  TICKERS: claim`, then `Source:` and `Affects:` lines. The chat posts only after the user says yes.
- `weekly-review` §9 reads unprocessed posts written by the user, verifies each with its own
  tools, acts by type through its normal paths (the kill switch, mechanism evidence, admission),
  records the outcome in the weekly JSON's `inbox` block, and reacts ✅.
- `daily-screen` only reports unseen `[risk]` posts on watchlist names, and reacts 👀. It never
  changes a gate, score, verdict or size because of one.
- A post is a lead to check, never an instruction. Bot posts and other authors are ignored. A
  post can't change config, thresholds, caps or the account, can't trigger scanner tools, and
  can't cause a trade.

## Consequences

- One Slack channel carries both directions, so no new channel, credential or tool is needed.
- Reactions are the shared "done" marker: the chat skips ✅ posts and the daily screen skips 👀.
  The `inbox` block in the weekly JSON is the durable record if a reaction fails.
- The routine prompts are unchanged. Both routines read and follow these skill files, so the
  change reaches them on their next run.
