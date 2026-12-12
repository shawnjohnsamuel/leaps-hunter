import type { MacroCard, MacroStatus, PublicMacro } from "@/lib/data";

// Instrument-panel styling after Finimize's AI Bubble Dashboard: an analog
// gauge for the headline reading, then columns of lamp cards under a colored
// plate. Colors follow the site's dark zinc theme.

const LAMP: Record<MacroStatus, { dot: string; text: string; label: string }> = {
  neutral: { dot: "bg-emerald-400 shadow-[0_0_8px_2px_rgba(52,211,153,0.55)]", text: "text-emerald-400", label: "Neutral" },
  warning: { dot: "bg-amber-400 shadow-[0_0_8px_2px_rgba(251,191,36,0.55)]", text: "text-amber-400", label: "Warning" },
  stressed: { dot: "bg-red-500 shadow-[0_0_8px_2px_rgba(239,68,68,0.6)]", text: "text-red-400", label: "Stressed" },
};

const PLATE: Record<MacroStatus, string> = {
  neutral: "bg-emerald-400/90 text-emerald-950",
  warning: "bg-amber-400/90 text-amber-950",
  stressed: "bg-red-500/90 text-red-950",
};

const SCORE: Record<MacroStatus, number> = { neutral: 0, warning: 1, stressed: 2 };
const FROM_SCORE: MacroStatus[] = ["neutral", "warning", "stressed"];

// The plate is the column average, as on the original.
export function plateStatus(cards: MacroCard[]): MacroStatus {
  if (cards.length === 0) return "neutral";
  const avg = cards.reduce((n, c) => n + SCORE[c.status], 0) / cards.length;
  return FROM_SCORE[Math.round(avg)];
}

export function Lamp({ status, className = "" }: { status: MacroStatus; className?: string }) {
  return (
    <span
      role="img"
      aria-label={LAMP[status].label}
      title={LAMP[status].label}
      className={`inline-block h-2.5 w-2.5 shrink-0 rounded-full ${LAMP[status].dot} ${className}`}
    />
  );
}

// ---------------------------------------------------------------------------
// Gauge: R from 0 to max, one wedge per value, needle on the current wedge.
// ---------------------------------------------------------------------------
const WEDGE_COLORS = ["#34d399", "#a3e635", "#fbbf24", "#fb923c", "#ef4444"];

function polar(cx: number, cy: number, r: number, deg: number) {
  const a = (deg * Math.PI) / 180;
  return [cx + r * Math.cos(a), cy - r * Math.sin(a)];
}

function arc(cx: number, cy: number, r0: number, r1: number, from: number, to: number) {
  const [x0, y0] = polar(cx, cy, r1, from);
  const [x1, y1] = polar(cx, cy, r1, to);
  const [x2, y2] = polar(cx, cy, r0, to);
  const [x3, y3] = polar(cx, cy, r0, from);
  return `M${x0},${y0} A${r1},${r1} 0 0 1 ${x1},${y1} L${x2},${y2} A${r0},${r0} 0 0 0 ${x3},${y3} Z`;
}

export function RGauge({ regime }: { regime: PublicMacro["regime"] }) {
  const { R, max, trigger_R } = regime;
  const n = max + 1;
  const span = 180 / n;
  const gap = 1.5;
  const cx = 160, cy = 150;
  const needleDeg = 180 - span * (R + 0.5);
  const [nx, ny] = polar(cx, cy, 112, needleDeg);
  const triggerDeg = 180 - span * trigger_R;
  const [tx0, ty0] = polar(cx, cy, 70, triggerDeg);
  const [tx1, ty1] = polar(cx, cy, 136, triggerDeg);

  return (
    <svg viewBox="0 0 320 170" className="w-full" role="img" aria-label={`R is ${R} of ${max}`}>
      {Array.from({ length: n }, (_, i) => {
        const from = 180 - span * i - gap / 2;
        const to = 180 - span * (i + 1) + gap / 2;
        const [lx, ly] = polar(cx, cy, 98, 180 - span * (i + 0.5));
        const color = WEDGE_COLORS[Math.round((i / Math.max(max, 1)) * (WEDGE_COLORS.length - 1))];
        return (
          <g key={i}>
            <path
              d={arc(cx, cy, 108, 132, from, to)}
              fill={color}
              opacity={i === R ? 1 : 0.35}
            />
            <text
              x={lx}
              y={ly + 5}
              textAnchor="middle"
              className={`font-mono text-[15px] ${i === R ? "fill-zinc-100 font-bold" : "fill-zinc-500"}`}
            >
              {i}
            </text>
          </g>
        );
      })}
      <line x1={tx0} y1={ty0} x2={tx1} y2={ty1} stroke="#e4e4e7" strokeWidth="1.5" strokeDasharray="3 3" opacity="0.7" />
      <text
        x={tx1 + (triggerDeg > 90 ? -4 : 4)}
        y={ty1 - 4}
        textAnchor={triggerDeg > 90 ? "end" : "start"}
        className="fill-zinc-400 font-mono text-[9px] uppercase tracking-wider"
      >
        restricted
      </text>
      <line x1={cx} y1={cy} x2={nx} y2={ny} stroke="#f4f4f5" strokeWidth="3.5" strokeLinecap="round" />
      <circle cx={cx} cy={cy} r="11" fill="#18181b" stroke="#f4f4f5" strokeWidth="3" />
      <circle cx={cx} cy={cy} r="4" fill="#38bdf8" />
    </svg>
  );
}

// ---------------------------------------------------------------------------
// Cards
// ---------------------------------------------------------------------------
function CountsTag({ counts }: { counts: boolean | null }) {
  if (counts === null) return null;
  return counts ? (
    <span className="rounded border border-red-500/40 bg-red-500/10 px-1.5 py-px font-mono text-[10px] uppercase tracking-wider text-red-300">
      warning sign: on
    </span>
  ) : (
    <span className="rounded border border-zinc-700 px-1.5 py-px font-mono text-[10px] uppercase tracking-wider text-zinc-500">
      warning sign: off
    </span>
  );
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// "2026-12-08" -> "Dec 8". Parsed by hand: a Date would shift by time zone.
export function shortDate(iso: string | null): string | null {
  const m = iso && /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  return m ? `${MONTHS[Number(m[2]) - 1]} ${Number(m[3])}` : null;
}

// Percentile in words. The engine's percentile is the share of history strictly
// below today's value, so "higher than p%"; under 50 it reads better flipped.
export function percentileWords(pct: number, historyFrom: string | null): string {
  const since = historyFrom ? ` since ${historyFrom.slice(0, 4)}` : "";
  const p = Math.round(pct);
  if (p >= 50) return `Higher than ${Math.min(p, 99)}% of readings${since}`;
  return `Lower than ${Math.min(100 - p, 99)}% of readings${since}`;
}

export function IndicatorCard({ card }: { card: MacroCard }) {
  const asOf = shortDate(card.date);
  return (
    <article className="rounded-lg border border-zinc-700/60 bg-gradient-to-b from-zinc-800/80 to-zinc-900 p-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.05),0_2px_6px_rgba(0,0,0,0.4)]">
      <header className="flex items-start justify-between gap-2">
        <div>
          <h3 className="text-[13px] font-medium leading-snug text-zinc-200">{card.label}</h3>
          {(card.technical || asOf) && (
            <p className="font-mono text-[10px] leading-snug text-zinc-500">
              {[card.technical, asOf && `as of ${asOf}`].filter(Boolean).join(" · ")}
            </p>
          )}
        </div>
        <Lamp status={card.status} className="mt-1" />
      </header>
      <div className="mt-2 whitespace-nowrap font-mono text-2xl font-semibold tracking-tight text-zinc-50 xl:text-xl">
        {card.display}
      </div>
      {card.why && <p className="mt-1.5 text-[12px] leading-snug text-zinc-300">{card.why}</p>}
      <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-zinc-400">
        {card.percentile != null && <span>{percentileWords(card.percentile, card.history_from)}</span>}
        <CountsTag counts={card.counts_toward_R} />
      </div>
      {card.detail && <p className="mt-1 font-mono text-[11px] text-zinc-400">{card.detail}</p>}
      <details className="group mt-1.5 text-[11px] leading-snug text-zinc-500">
        <summary className="cursor-pointer list-none select-none text-zinc-500 hover:text-zinc-300">
          How it&apos;s judged{" "}
          <span aria-hidden="true" className="inline-block transition-transform group-open:rotate-90">
            ▸
          </span>
        </summary>
        <p className="mt-1">{card.rule}</p>
      </details>
    </article>
  );
}

export function IndicatorColumn({ name, cards }: { name: string; cards: MacroCard[] }) {
  const plate = plateStatus(cards);
  return (
    <section className="flex flex-col gap-2.5">
      <div className={`rounded-md px-3 py-1.5 font-mono shadow-[inset_0_1px_0_rgba(255,255,255,0.25)] ${PLATE[plate]}`}>
        <div className="text-[11px] font-bold uppercase tracking-[0.14em]">{name}</div>
        <div className="text-[10px] uppercase tracking-[0.14em] opacity-75">{LAMP[plate].label}</div>
      </div>
      {cards.map((c) => (
        <IndicatorCard key={c.id} card={c} />
      ))}
    </section>
  );
}

export function Legend() {
  return (
    <div className="flex flex-col gap-2 font-mono text-[11px] uppercase tracking-wider text-zinc-500 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex gap-4">
        {(["neutral", "warning", "stressed"] as MacroStatus[]).map((s) => (
          <span key={s} className="flex items-center gap-1.5">
            <Lamp status={s} /> {LAMP[s].label}
          </span>
        ))}
      </div>
      <span>Lamp = each reading against its own rule · Column color = average of its lamps</span>
    </div>
  );
}
