import { getMacro } from "@/lib/data";
import {
  CompactGroup,
  IndicatorColumn,
  Legend,
  RGauge,
  RHistory,
  shortDate,
  weekAgoWords,
} from "@/components/macro";
import { Disclaimer } from "@/components/ui";

export const metadata = { title: "Macro — Take the LEAP" };

export default function MacroPage() {
  const m = getMacro();

  if (!m) {
    return (
      <main className="mx-auto max-w-3xl px-6 py-12">
        <h1 className="mb-4 text-3xl font-black tracking-tight text-zinc-100">Macro</h1>
        <p className="text-zinc-400">No macro reading has been published yet.</p>
      </main>
    );
  }

  const { regime } = m;
  // Words for the gauge: everything at or past the trigger is Restricted, one
  // below it Cautious, the rest Calm.
  const mode =
    regime.R >= regime.trigger_R
      ? { word: "Restricted", color: "text-red-400" }
      : regime.R === regime.trigger_R - 1
        ? { word: "Cautious", color: "text-amber-400" }
        : { word: "Calm", color: "text-emerald-400" };
  const calmTo = regime.trigger_R - 2;
  const zones = [
    calmTo >= 0 && { range: calmTo > 0 ? `0–${calmTo}` : "0", word: "Calm", color: "text-emerald-400" },
    regime.trigger_R >= 1 && { range: `${regime.trigger_R - 1}`, word: "Cautious", color: "text-amber-400" },
    {
      range: regime.trigger_R === regime.max ? `${regime.max}` : `${regime.trigger_R}–${regime.max}`,
      word: "Restricted",
      color: "text-red-400",
    },
  ].filter((z): z is { range: string; word: string; color: string } => Boolean(z));
  const half = regime.size_vs_normal === 0.5 ? "half its usual size" : "a smaller size";
  const sizing = regime.restricted
    ? `The screener only takes setups scoring ${regime.score_threshold}+${
        regime.score_threshold_normal ? ` (normally ${regime.score_threshold_normal}+)` : ""
      }, at ${half}.`
    : `The screener runs normally: setups scoring ${regime.score_threshold}+ qualify, at full size.`;
  const cardCount = m.groups.reduce((n, g) => n + g.cards.length, 0);
  const weekAgo = weekAgoWords(regime);
  const hasWeek = m.groups.some((g) => g.cards.some((c) => c.week));

  const howToRead = (
    <>
      <p>
        The gauge counts how many of {regime.max} warning signs are on: expensive stocks,
        complacent lenders, high long-term rates after inflation, and the Fed draining money. At{" "}
        {regime.trigger_R} or more the screener turns <span className="text-red-400">restricted</span>:
        pickier, and smaller.
      </p>
      <p className="mt-2">
        Separately, two emergency brakes (credit stress and an inflation shock) stop all new picks
        while on.{" "}
        {m.hard_gate_active ? (
          <span className="text-red-400">One is on now.</span>
        ) : (
          <span className="text-emerald-400">Neither is on.</span>
        )}
      </p>
      <p className="mt-2 text-zinc-400">
        Each reading&apos;s lamp shows its own rule: green normal, amber worth watching, red a warning.
        {hasWeek && " Arrows show the change over the past week; up or down is not good or bad by itself."}
      </p>
    </>
  );

  return (
    <main className="mx-auto max-w-7xl px-4 py-8 sm:px-6 sm:py-12">
      <div className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)] sm:p-6">
        <header className="mb-5 flex flex-wrap items-end justify-between gap-2">
          <div>
            <h1 className="font-mono text-xl font-bold uppercase tracking-[0.25em] text-zinc-100 sm:text-2xl">
              Macro dashboard
            </h1>
            <p className="mt-1 font-mono text-[11px] uppercase tracking-wider text-zinc-500">
              {cardCount} readings · updated {shortDate(m.date)} · market data through {shortDate(m.as_of)}
            </p>
          </div>
          {!m.sources_ok && (
            <span className="rounded border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 font-mono text-[11px] uppercase tracking-wider text-amber-300">
              some sources stale
            </span>
          )}
        </header>

        {m.headline && (
          <p className="mb-6 max-w-4xl border-l-2 border-zinc-600 pl-4 text-base leading-relaxed text-zinc-200 sm:text-lg">
            {m.headline}
          </p>
        )}

        <div className="grid gap-5 lg:grid-cols-[270px_1fr]">
          {/* Gauge column */}
          <aside className="flex flex-col gap-4">
            <div className="rounded-xl border border-zinc-700/60 bg-gradient-to-b from-zinc-800 to-zinc-900 p-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
              <div className="mx-auto max-w-[260px] lg:max-w-none">
                <RGauge regime={regime} />
              </div>
              <p className="font-mono text-[10px] uppercase tracking-wider text-zinc-500">Warning signs on</p>
              <div className="mt-1 flex items-end gap-3">
                <div className="font-mono text-5xl font-bold leading-none text-zinc-50">
                  {regime.R}
                  <span className="text-lg font-normal text-zinc-500">/{regime.max}</span>
                </div>
                <div
                  className={`mb-1 rounded bg-black px-2 py-1 font-mono text-xs font-bold uppercase tracking-[0.2em] ${mode.color}`}
                >
                  {mode.word}
                </div>
              </div>
              {weekAgo && <p className="mt-1.5 text-[12px] text-zinc-400">{weekAgo}</p>}
              <p className="mt-2 flex flex-wrap gap-x-3 font-mono text-[10px] uppercase tracking-wider text-zinc-500">
                {zones.map((z) => (
                  <span key={z.word}>
                    {z.range} <span className={z.color}>{z.word}</span>
                  </span>
                ))}
              </p>
              <p className="mt-3 text-[13px] leading-snug text-zinc-300">{sizing}</p>
            </div>

            {m.history && m.history.length > 1 && (
              <RHistory history={m.history} max={regime.max} trigger_R={regime.trigger_R} />
            )}

            <details className="group rounded-xl border border-zinc-800 bg-black/70 p-4 font-mono text-[12px] leading-relaxed text-zinc-300 sm:hidden">
              <summary className="cursor-pointer list-none text-[10px] uppercase tracking-wider text-zinc-500 [&::-webkit-details-marker]:hidden">
                How to read it{" "}
                <span aria-hidden="true" className="inline-block transition-transform group-open:rotate-90">
                  ▸
                </span>
              </summary>
              <div className="mt-2">{howToRead}</div>
            </details>
            <div className="hidden rounded-xl border border-zinc-800 bg-black/70 p-4 font-mono text-[12px] leading-relaxed text-zinc-300 sm:block">
              <p className="mb-2 text-[10px] uppercase tracking-wider text-zinc-500">How to read it</p>
              {howToRead}
            </div>
          </aside>

          {/* Indicator grid */}
          <div className="flex flex-col gap-4">
            {/* Phones: compact rows, tap for the full card text */}
            <div className="flex flex-col gap-2.5 sm:hidden">
              <p className="font-mono text-[10px] uppercase tracking-wider text-zinc-500">
                Tap a reading for what it means{hasWeek && " · arrows: change over the past week"}
              </p>
              {m.groups.map((g) => (
                <CompactGroup key={g.name} name={g.name} cards={g.cards} />
              ))}
            </div>
            <div className="hidden gap-3 sm:grid sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
              {m.groups.map((g) => (
                <IndicatorColumn key={g.name} name={g.name} cards={g.cards} />
              ))}
            </div>
            <Legend />
          </div>
        </div>
      </div>

      <p className="mt-6 text-xs leading-relaxed text-zinc-500">
        {m.disclaimer} This page describes what the screener does; it is not a recommendation for you.
        Comparisons are against each series&apos; published history, which starts in the year shown (FRED
        keeps only about three years of the credit-spread data). Updated after each macro refresh, usually
        once a weekday.
      </p>

      <div className="mt-6">
        <Disclaimer />
      </div>
    </main>
  );
}
