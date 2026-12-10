import { getMacro } from "@/lib/data";
import { IndicatorColumn, Legend, RGauge } from "@/components/macro";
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
  const cardCount = m.groups.reduce((n, g) => n + g.cards.length, 0);

  return (
    <main className="mx-auto max-w-7xl px-4 py-8 sm:px-6 sm:py-12">
      <div className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)] sm:p-6">
        <header className="mb-5 flex flex-wrap items-end justify-between gap-2">
          <div>
            <h1 className="font-mono text-xl font-bold uppercase tracking-[0.25em] text-zinc-100 sm:text-2xl">
              Macro dashboard
            </h1>
            <p className="mt-1 font-mono text-[11px] uppercase tracking-wider text-zinc-500">
              LEAPS Hunter v7 · {cardCount} readings · refreshed {m.date} · daily series through {m.as_of}
            </p>
          </div>
          {!m.sources_ok && (
            <span className="rounded border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 font-mono text-[11px] uppercase tracking-wider text-amber-300">
              some sources stale
            </span>
          )}
        </header>

        <div className="grid gap-5 lg:grid-cols-[270px_1fr]">
          {/* Gauge column */}
          <aside className="flex flex-col gap-4">
            <div className="rounded-xl border border-zinc-700/60 bg-gradient-to-b from-zinc-800 to-zinc-900 p-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]">
              <RGauge regime={regime} />
              <div className="mt-1 flex items-end gap-3">
                <div className="font-mono text-5xl font-bold leading-none text-zinc-50">
                  {regime.R}
                  <span className="text-lg font-normal text-zinc-500">/{regime.max}</span>
                </div>
                <div
                  className={`mb-1 rounded bg-black px-2 py-1 font-mono text-xs font-bold uppercase tracking-[0.2em] ${
                    regime.restricted ? "text-red-400" : "text-emerald-400"
                  }`}
                >
                  {regime.restricted ? "Restricted" : "Normal"}
                </div>
              </div>
              <p className="mt-3 font-mono text-[11px] uppercase tracking-wider text-zinc-400">
                Entries need score ≥{regime.score_threshold} · Kelly ×{regime.kelly_multiplier}
              </p>
            </div>

            <div className="rounded-xl border border-zinc-800 bg-black/70 p-4 font-mono text-[12px] leading-relaxed text-zinc-300">
              <p className="mb-2 text-[10px] uppercase tracking-wider text-zinc-500">How to read it</p>
              <p>
                <span className="text-zinc-100">R</span> counts how many of four warning signs are on: rich
                valuations, complacent credit, high real yields and shrinking Fed liquidity. At R ≥{" "}
                {regime.trigger_R} the screen goes <span className="text-red-400">restricted</span>: only
                high-scoring entries, at smaller size.
              </p>
              <p className="mt-2">
                Separately, two hard gates stop all new entries while active.{" "}
                {m.hard_gate_active ? (
                  <span className="text-red-400">A gate is active now.</span>
                ) : (
                  <span className="text-emerald-400">Neither is active.</span>
                )}
              </p>
            </div>
          </aside>

          {/* Indicator grid */}
          <div className="flex flex-col gap-4">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
              {m.groups.map((g) => (
                <IndicatorColumn key={g.name} name={g.name} cards={g.cards} />
              ))}
            </div>
            <Legend />
          </div>
        </div>
      </div>

      <p className="mt-6 text-xs leading-relaxed text-zinc-500">
        {m.disclaimer} Percentiles are against each series&apos; published history, which starts in the year
        shown (FRED keeps only about three years of the ICE BofA credit spreads). Updated after each
        macro refresh, usually once a weekday.
      </p>

      <div className="mt-6">
        <Disclaimer />
      </div>
    </main>
  );
}
