'use client';

/**
 * Usage & cost (rebuilt 2026-12-24, Donny: "show cost per choom and how its broke out").
 * Data: GET /api/token-usage?action=costs (lib/usage-costs.ts); prices: lib/model-prices.ts.
 * Colors: fixed per Choom (never by rank) and per cost part, both validated for colour
 * blindness in light and dark (dataviz validate_palette.js); every chart has a table too.
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useRouter } from 'next/navigation';
import { ArrowLeft, DollarSign, Loader2, RefreshCw, Tag } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Button } from '@/components/ui/button';
import { ScrollArea } from '@/components/ui/scroll-area';
import { cn } from '@/lib/utils';

// =============================================================================
// Types (lib/usage-costs.ts CostReport, as JSON)
// =============================================================================

interface Parts { input: number; cacheWrite: number; cacheRead: number; output: number }
interface Agg {
  usd: number; estimatedUsd: number; unpriced: number; requests: number;
  promptTokens: number; cachedTokens: number; cacheWriteTokens: number; completionTokens: number;
  parts: Parts; uncachedUsd: number;
}
interface ChoomReport extends Agg { id: string; name: string; byKind: Record<string, Agg>; byModel: Record<string, Agg & { kind: string }> }
interface Price { input: number; output: number; cacheRead?: number; cacheWrite5m?: number; cacheWrite1h?: number }
interface ModelInUse { model: string; kind: string; price: Price | null; from: string | null; requests: number; usd: number }
interface RecentRow {
  id: string; at: string; choomName: string; source: string; model: string; kind: string;
  promptTokens: number; cachedTokens: number | null; cacheWriteTokens: number | null; completionTokens: number;
  usd: number | null; estimated: boolean; costSource: string | null; iterations: number; toolCalls: number; durationMs: number | null;
}
interface SourceState { checkedAt: string | null; ok: boolean; error?: string; count: number }
interface PriceChange { at: string; source: string; model: string; field: string; from: number | null; to: number | null }
interface CostReport {
  totals: Agg; days: number; chooms: ChoomReport[];
  daily: Array<{ date: string; total: number; byChoom: Record<string, number> }>;
  models: ModelInUse[]; recent: RecentRow[];
  prices: { anthropic: SourceState; openrouter: SourceState; changes: PriceChange[] };
}

type Period = 'day' | 'week' | 'month' | 'year' | 'all';
const PERIODS: { id: Period; label: string; words: string }[] = [
  { id: 'day', label: 'Today', words: 'today' },
  { id: 'week', label: '7 days', words: 'in the last 7 days' },
  { id: 'month', label: '30 days', words: 'in the last 30 days' },
  { id: 'year', label: 'Year', words: 'in the last year' },
  { id: 'all', label: 'All time', words: 'since records began' },
];

// Fixed colour per Choom (categorical slots 1-4), so a filter never repaints anyone.
const CHOOM_SLOT: Record<string, string> = { Aloy: 'var(--c-1)', Genesis: 'var(--c-2)', Eve: 'var(--c-3)', Optic: 'var(--c-4)' };
const CHOOM_ORDER = ['Aloy', 'Genesis', 'Eve', 'Optic'];
const choomColor = (name: string) => CHOOM_SLOT[name] || 'var(--c-other)';

const PARTS: { key: keyof Parts; label: string; color: string; help: string }[] = [
  { key: 'input', label: 'New prompt', color: 'var(--p-1)', help: 'prompt tokens sent fresh (not cached)' },
  { key: 'cacheWrite', label: 'Cache writes', color: 'var(--p-2)', help: 'saving her prompt to the cache (Claude: 1.25x, or 2x for an hour)' },
  { key: 'cacheRead', label: 'Cache reads', color: 'var(--p-3)', help: 're-reading the saved prompt (Claude: 0.05x)' },
  { key: 'output', label: 'Replies', color: 'var(--p-4)', help: 'what she wrote, thinking included' },
];

const KIND_LABEL: Record<string, string> = {
  chat: 'Chats with you', heartbeat: 'Wake-ups', group: 'Rooms', delegation: 'Jobs for a sister',
};
const PROVIDER_LABEL: Record<string, string> = { anthropic: 'Anthropic', openrouter: 'OpenRouter', local: 'Local (free)', other: 'Other' };

// =============================================================================
// Formatting
// =============================================================================

function usd(x: number | null | undefined): string {
  if (x === null || x === undefined) return '—';
  if (x === 0) return '$0';
  const a = Math.abs(x);
  if (a < 0.01) return `$${x.toFixed(4)}`;
  if (a < 1) return `$${x.toFixed(3)}`;
  if (a < 1000) return `$${x.toFixed(2)}`;
  return `$${Math.round(x).toLocaleString()}`;
}

function tokens(n: number): string {
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(1) + 'M';
  if (n >= 1_000) return (n / 1_000).toFixed(1) + 'K';
  return String(n);
}

function pct(part: number, whole: number): string {
  return whole > 0 ? `${Math.round((100 * part) / whole)}%` : '—';
}

function ago(iso: string | null): string {
  if (!iso) return 'never';
  const s = (Date.now() - Date.parse(iso)) / 1000;
  if (s < 90) return 'just now';
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 129600) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}

function perM(x: number | undefined): string {
  if (x === undefined) return '—';
  return x >= 0.1 ? `$${x.toFixed(2)}` : `$${x.toFixed(3)}`;
}

function shortModel(m: string): string {
  return m.split('/').pop() || m;
}

function when(iso: string): string {
  const d = new Date(iso);
  const today = new Date().toDateString() === d.toDateString();
  const time = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  return today ? time : `${d.toLocaleDateString([], { month: 'short', day: 'numeric' })} ${time}`;
}

// =============================================================================
// Small pieces
// =============================================================================

function Dot({ color }: { color: string }) {
  return <span className="inline-block h-2.5 w-2.5 rounded-full shrink-0" style={{ background: color }} aria-hidden />;
}

function Section({ title, sub, right, children }: { title: string; sub?: React.ReactNode; right?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-border bg-card p-4">
      <div className="flex items-start justify-between gap-3 mb-3">
        <div>
          <h2 className="text-sm font-semibold">{title}</h2>
          {sub && <p className="text-xs text-muted-foreground mt-0.5">{sub}</p>}
        </div>
        {right}
      </div>
      {children}
    </section>
  );
}

/** One horizontal 100% bar of cost parts, 2px surface gaps, with the parts named below. */
function PartsBar({ parts, total }: { parts: Parts; total: number }) {
  if (total <= 0) return <p className="text-xs text-muted-foreground">Nothing paid (local models are free).</p>;
  return (
    <div>
      <div className="flex h-3 w-full gap-[2px]" role="img" aria-label={PARTS.map(p => `${p.label} ${usd(parts[p.key])}`).join(', ')}>
        {PARTS.filter(p => parts[p.key] > 0).map((p, i, shown) => (
          <div
            key={p.key}
            title={`${p.label}: ${usd(parts[p.key])} (${pct(parts[p.key], total)})`}
            className={cn('h-full', i === 0 && 'rounded-l-[4px]', i === shown.length - 1 && 'rounded-r-[4px]')}
            style={{ width: `${(100 * parts[p.key]) / total}%`, minWidth: 2, background: p.color }}
          />
        ))}
      </div>
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
        {PARTS.map(p => (
          <span key={p.key} className="flex items-center gap-1.5" title={p.help}>
            <Dot color={p.color} />
            {p.label} <span className="text-foreground tabular-nums">{usd(parts[p.key])}</span>
            <span>({pct(parts[p.key], total)})</span>
          </span>
        ))}
      </div>
    </div>
  );
}

/** A stacked segment: square, except the day's top one, which gets the 4px rounded end. */
function StackSeg(props: { x?: number; y?: number; width?: number; height?: number; fill?: string; top: boolean }) {
  const { x = 0, y = 0, width = 0, height = 0, fill, top } = props;
  if (height <= 0 || width <= 0) return null;
  const r = top ? Math.min(4, width / 2, height) : 0;
  const d = `M${x},${y + height} L${x},${y + r} Q${x},${y} ${x + r},${y} L${x + width - r},${y} Q${x + width},${y} ${x + width},${y + r} L${x + width},${y + height} Z`;
  return <path d={d} fill={fill} stroke="rgb(var(--card))" strokeWidth={2} />;
}

function Th({ children, right }: { children: React.ReactNode; right?: boolean }) {
  return <th className={cn('py-1.5 px-2 font-medium text-muted-foreground whitespace-nowrap', right ? 'text-right' : 'text-left')}>{children}</th>;
}
function Td({ children, right, className }: { children: React.ReactNode; right?: boolean; className?: string }) {
  return <td className={cn('py-1.5 px-2 whitespace-nowrap', right && 'text-right tabular-nums', className)}>{children}</td>;
}

// =============================================================================
// Page
// =============================================================================

export default function UsagePage() {
  const router = useRouter();
  const [period, setPeriod] = useState<Period>('month');
  const [choomId, setChoomId] = useState('');
  const [chooms, setChooms] = useState<{ id: string; name: string }[]>([]);
  const [report, setReport] = useState<CostReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [recentShown, setRecentShown] = useState(50);
  const [dailyTable, setDailyTable] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({ action: 'costs', period });
      if (choomId) params.set('choomId', choomId);
      const [r, f] = await Promise.all([
        fetch(`/api/token-usage?${params}`),
        fetch('/api/token-usage?action=filters'),
      ]);
      const d = await r.json();
      if (!d.success) throw new Error(d.error || 'failed');
      setReport(d.data);
      const fd = await f.json().catch(() => null);
      if (fd?.data?.chooms) setChooms(fd.data.chooms);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load usage data');
    } finally {
      setLoading(false);
    }
  }, [period, choomId]);

  useEffect(() => { load(); }, [load]);

  const checkPrices = async () => {
    setChecking(true);
    try {
      await fetch('/api/token-usage', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'check-prices' }) });
      await load();
    } finally {
      setChecking(false);
    }
  };

  const periodWords = PERIODS.find(p => p.id === period)!.words;
  const t = report?.totals;
  const perMonth = t && report && period !== 'day' ? (t.usd / report.days) * 30 : null;
  const savedByCache = t ? t.uncachedUsd - t.usd : 0;

  const choomNames = useMemo(() => {
    const names = new Set((report?.chooms || []).map(c => c.name));
    return [...CHOOM_ORDER.filter(n => names.has(n)), ...[...names].filter(n => !CHOOM_ORDER.includes(n)).sort()];
  }, [report]);
  const dailyData = useMemo(() => (report?.daily || []).map(d => {
    const top = [...choomNames].reverse().find(n => (d.byChoom[n] ?? 0) > 0) ?? null;
    return { ...d.byChoom, date: d.date.slice(5), fullDate: d.date, total: d.total, _top: top };
  }), [report, choomNames]);

  return (
    <div className="usage-viz min-h-screen bg-background flex flex-col">
      <style>{`
        .usage-viz { --c-1:#257de0; --c-2:#f47230; --c-3:#00b894; --c-4:#f2a600; --c-other:#8a8a8a;
                     --p-1:#ee7fac; --p-2:#008a17; --p-3:#6a4ce2; --p-4:#ec4647; }
        .dark .usage-viz { --c-1:#338ced; --c-2:#e76624; --c-3:#00a888; --c-4:#d28e05; --c-other:#7a7a7a;
                           --p-1:#e24d8b; --p-2:#0aac23; --p-3:#9887ef; --p-4:#eb6263; }
      `}</style>

      <header className="border-b border-border bg-card px-6 py-4">
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-3">
            <Button variant="ghost" size="sm" onClick={() => router.push('/')} className="-ml-2" aria-label="Back">
              <ArrowLeft className="h-4 w-4" />
            </Button>
            <div>
              <h1 className="text-lg font-semibold flex items-center gap-2"><DollarSign className="h-5 w-5" />Usage &amp; cost</h1>
              <p className="text-xs text-muted-foreground mt-0.5">
                {t ? <>{usd(t.usd)} {periodWords} · {t.requests.toLocaleString()} requests · prices checked {ago(report!.prices.anthropic.checkedAt)}</> : 'Loading…'}
              </p>
            </div>
          </div>
          <Button variant="outline" size="sm" onClick={load} aria-label="Refresh"><RefreshCw className="h-4 w-4" /></Button>
        </div>
        <div className="flex items-center gap-3 flex-wrap">
          <div className="flex items-center gap-1 rounded-lg border border-border p-0.5">
            {PERIODS.map(p => (
              <button
                key={p.id}
                onClick={() => setPeriod(p.id)}
                className={cn('px-2.5 py-1 text-xs font-medium rounded-md transition-colors',
                  period === p.id ? 'bg-primary/15 text-primary' : 'text-muted-foreground hover:text-foreground hover:bg-muted/50')}
              >
                {p.label}
              </button>
            ))}
          </div>
          {chooms.length > 1 && (
            <select value={choomId} onChange={e => setChoomId(e.target.value)} className="h-8 text-xs rounded-md bg-muted border border-border px-2 min-w-[120px]">
              <option value="">All Chooms</option>
              {chooms.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          )}
        </div>
      </header>

      <ScrollArea className="flex-1">
        <div className="p-6 space-y-5 max-w-[1400px]">
          {error ? (
            <div className="text-center py-16 text-muted-foreground">
              <p className="text-sm">{error}</p>
              <Button variant="outline" size="sm" className="mt-4" onClick={load}>Retry</Button>
            </div>
          ) : loading && !report ? (
            <div className="flex items-center justify-center py-16 text-muted-foreground"><Loader2 className="h-6 w-6 animate-spin mr-2" />Loading…</div>
          ) : !report || report.totals.requests === 0 ? (
            <p className="text-center py-16 text-sm text-muted-foreground">Nothing used {periodWords}.</p>
          ) : (
            <>
              {/* Headline figures */}
              <div className="grid grid-cols-2 lg:grid-cols-6 gap-3">
                <div className="rounded-xl border border-border bg-card p-4 col-span-2">
                  <p className="text-xs text-muted-foreground">Spent {periodWords}</p>
                  <p className="text-3xl font-semibold mt-1">{usd(t!.usd)}</p>
                  {perMonth !== null && <p className="text-xs text-muted-foreground mt-1">≈ {usd(perMonth)} a month at this pace</p>}
                  {t!.estimatedUsd > 0.005 && (
                    <p className="text-xs text-muted-foreground mt-1">{usd(t!.estimatedUsd)} of it worked out from tokens at today&apos;s prices (older records)</p>
                  )}
                  {t!.unpriced > 0 && <p className="text-xs text-muted-foreground mt-1">{t!.unpriced} requests on a model with no known price are not counted</p>}
                  <p className="text-xs text-muted-foreground mt-2">
                    Prompt cache saved {usd(Math.max(0, savedByCache))} · {pct(t!.cachedTokens, t!.promptTokens)} of prompt tokens read from it
                  </p>
                </div>
                {report.chooms.slice().sort((a, b) => choomNames.indexOf(a.name) - choomNames.indexOf(b.name)).map(c => (
                  <div key={c.id} className="rounded-xl border border-border bg-card p-4">
                    <p className="text-xs text-muted-foreground flex items-center gap-1.5"><Dot color={choomColor(c.name)} />{c.name}</p>
                    <p className="text-2xl font-semibold mt-1">{usd(c.usd)}</p>
                    <p className="text-xs text-muted-foreground mt-1">{pct(c.usd, t!.usd)} of the total · {usd(c.requests ? c.usd / c.requests : 0)} a request</p>
                    <p className="text-xs text-muted-foreground mt-1">
                      {Object.entries(c.byKind).sort((a, b) => b[1].usd - a[1].usd).filter(([, a]) => a.usd > 0).slice(0, 3)
                        .map(([k, a]) => `${KIND_LABEL[k] || k} ${usd(a.usd)}`).join(' · ') || 'all free'}
                    </p>
                  </div>
                ))}
              </div>

              {/* Spend per day, stacked by Choom */}
              {dailyData.length > 1 && (
                <Section
                  title="Spent per day"
                  sub="Each Choom's share of the day. Hover a day for the numbers."
                  right={<button onClick={() => setDailyTable(v => !v)} className="text-xs text-muted-foreground hover:text-foreground underline underline-offset-2">{dailyTable ? 'Show chart' : 'Show as table'}</button>}
                >
                  {dailyTable ? (
                    <div className="overflow-x-auto">
                      <table className="text-xs w-full">
                        <thead><tr className="border-b border-border"><Th>Day</Th>{choomNames.map(n => <Th key={n} right>{n}</Th>)}<Th right>Total</Th></tr></thead>
                        <tbody>
                          {[...report.daily].reverse().map(d => (
                            <tr key={d.date} className="border-b border-border/50">
                              <Td>{d.date}</Td>
                              {choomNames.map(n => <Td key={n} right>{usd(d.byChoom[n] ?? 0)}</Td>)}
                              <Td right className="font-medium">{usd(d.total)}</Td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <>
                      <div className="h-64 text-muted-foreground">
                        <ResponsiveContainer width="100%" height="100%">
                          <BarChart data={dailyData} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                            <CartesianGrid vertical={false} stroke="currentColor" strokeOpacity={0.12} />
                            <XAxis dataKey="date" tick={{ fontSize: 11, fill: 'currentColor' }} tickLine={false} axisLine={{ stroke: 'currentColor', strokeOpacity: 0.3 }} />
                            <YAxis tick={{ fontSize: 11, fill: 'currentColor' }} tickLine={false} axisLine={false} width={48}
                              tickFormatter={(v: number) => (v >= 1 ? `$${v.toFixed(0)}` : `$${v.toFixed(2)}`)} />
                            <Tooltip
                              cursor={{ fill: 'currentColor', fillOpacity: 0.06 }}
                              content={({ active, payload }) => {
                                if (!active || !payload?.length) return null;
                                const row = payload[0].payload as { fullDate: string; total: number } & Record<string, number>;
                                return (
                                  <div className="rounded-lg border border-border bg-card px-3 py-2 text-xs shadow-md">
                                    <p className="font-medium mb-1">{row.fullDate}</p>
                                    {choomNames.filter(n => (row[n] ?? 0) > 0).map(n => (
                                      <p key={n} className="flex items-center gap-1.5"><Dot color={choomColor(n)} />{n}<span className="ml-auto pl-3 tabular-nums">{usd(row[n])}</span></p>
                                    ))}
                                    <p className="mt-1 pt-1 border-t border-border flex">Total<span className="ml-auto pl-3 tabular-nums font-medium">{usd(row.total)}</span></p>
                                  </div>
                                );
                              }}
                            />
                            {choomNames.map(n => (
                              <Bar key={n} dataKey={n} stackId="day" fill={choomColor(n)} maxBarSize={24} isAnimationActive={false}
                                shape={(p: unknown) => {
                                  const sp = p as { x?: number; y?: number; width?: number; height?: number; payload?: { _top?: string | null } };
                                  return <StackSeg x={sp.x} y={sp.y} width={sp.width} height={sp.height} fill={choomColor(n)} top={sp.payload?._top === n} />;
                                }} />
                            ))}
                          </BarChart>
                        </ResponsiveContainer>
                      </div>
                      <div className="mt-2 flex flex-wrap gap-4 text-xs text-muted-foreground">
                        {choomNames.map(n => <span key={n} className="flex items-center gap-1.5"><Dot color={choomColor(n)} />{n}</span>)}
                      </div>
                    </>
                  )}
                </Section>
              )}

              {/* Where each Choom's money goes */}
              <div className="grid gap-4 xl:grid-cols-2">
                {report.chooms.slice().sort((a, b) => choomNames.indexOf(a.name) - choomNames.indexOf(b.name)).map(c => (
                  <Section
                    key={c.id}
                    title={`${c.name}: ${usd(c.usd)}`}
                    sub={<>{c.requests.toLocaleString()} requests · {tokens(c.promptTokens)} prompt tokens ({pct(c.cachedTokens, c.promptTokens)} from cache) · {tokens(c.completionTokens)} in replies</>}
                  >
                    <PartsBar parts={c.parts} total={c.usd} />
                    <div className="overflow-x-auto mt-4">
                      <table className="text-xs w-full">
                        <thead><tr className="border-b border-border"><Th>What</Th><Th right>Requests</Th><Th right>Prompt</Th><Th right>From cache</Th><Th right>Cost</Th><Th right>Each</Th></tr></thead>
                        <tbody>
                          {Object.entries(c.byKind).sort((a, b) => b[1].usd - a[1].usd || b[1].requests - a[1].requests).map(([k, a]) => (
                            <tr key={k} className="border-b border-border/50">
                              <Td>{KIND_LABEL[k] || k}</Td><Td right>{a.requests.toLocaleString()}</Td><Td right>{tokens(a.promptTokens)}</Td>
                              <Td right>{pct(a.cachedTokens, a.promptTokens)}</Td><Td right className="font-medium">{usd(a.usd)}</Td><Td right>{usd(a.requests ? a.usd / a.requests : 0)}</Td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                      <table className="text-xs w-full mt-3">
                        <thead><tr className="border-b border-border"><Th>Model</Th><Th>Where</Th><Th right>Requests</Th><Th right>Cost</Th><Th right>Each</Th></tr></thead>
                        <tbody>
                          {Object.entries(c.byModel).sort((a, b) => b[1].usd - a[1].usd || b[1].requests - a[1].requests).map(([m, a]) => (
                            <tr key={m} className="border-b border-border/50">
                              <Td className="font-mono">{shortModel(m)}</Td><Td>{PROVIDER_LABEL[a.kind] || a.kind}</Td><Td right>{a.requests.toLocaleString()}</Td>
                              <Td right className="font-medium">{usd(a.usd)}</Td><Td right>{usd(a.requests ? a.usd / a.requests : 0)}</Td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </Section>
                ))}
              </div>

              {/* Models and prices */}
              <Section
                title="Models and prices"
                sub={<>Per million tokens. Anthropic&apos;s price page: checked {ago(report.prices.anthropic.checkedAt)}{report.prices.anthropic.ok ? ` (${report.prices.anthropic.count} models)` : ` — failed: ${report.prices.anthropic.error}`}. OpenRouter: checked {ago(report.prices.openrouter.checkedAt)}{report.prices.openrouter.ok ? ` (${report.prices.openrouter.count} models)` : ` — failed: ${report.prices.openrouter.error}`}. Checked again by itself once a day.</>}
                right={<Button variant="outline" size="sm" onClick={checkPrices} disabled={checking}>{checking ? <Loader2 className="h-3.5 w-3.5 animate-spin mr-1.5" /> : <Tag className="h-3.5 w-3.5 mr-1.5" />}Check prices now</Button>}
              >
                <div className="overflow-x-auto">
                  <table className="text-xs w-full">
                    <thead><tr className="border-b border-border">
                      <Th>Model</Th><Th>Where</Th><Th right>Prompt</Th><Th right>Cache write</Th><Th right>Write 1 h</Th><Th right>Cache read</Th><Th right>Reply</Th><Th right>Requests</Th><Th right>Cost</Th><Th>Price from</Th>
                    </tr></thead>
                    <tbody>
                      {report.models.map(m => (
                        <tr key={`${m.kind}:${m.model}`} className="border-b border-border/50">
                          <Td className="font-mono">{m.model}</Td><Td>{PROVIDER_LABEL[m.kind] || m.kind}</Td>
                          {m.kind === 'local'
                            ? <Td right className="text-muted-foreground" >free</Td>
                            : <Td right>{perM(m.price?.input)}</Td>}
                          <Td right>{m.kind === 'local' ? '' : perM(m.price?.cacheWrite5m)}</Td>
                          <Td right>{m.kind === 'local' ? '' : perM(m.price?.cacheWrite1h)}</Td>
                          <Td right>{m.kind === 'local' ? '' : perM(m.price?.cacheRead)}</Td>
                          <Td right>{m.kind === 'local' ? '' : perM(m.price?.output)}</Td>
                          <Td right>{m.requests.toLocaleString()}</Td><Td right className="font-medium">{usd(m.usd)}</Td>
                          <Td className="text-muted-foreground">{m.from || 'no price found'}</Td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {report.prices.changes.length > 0 ? (
                  <div className="mt-3 text-xs">
                    <p className="font-medium mb-1">Price changes seen</p>
                    {report.prices.changes.map((ch, i) => (
                      <p key={i} className="text-muted-foreground">
                        {new Date(ch.at).toLocaleDateString()} · <span className="font-mono">{ch.model}</span> {ch.field}: {perM(ch.from ?? undefined)} → {perM(ch.to ?? undefined)}
                      </p>
                    ))}
                  </div>
                ) : <p className="mt-3 text-xs text-muted-foreground">No price changes seen for these models.</p>}
              </Section>

              {/* Recent requests, newest first */}
              <Section title="Recent requests" sub="One row per reply or wake-up, all its rounds together. ~ = worked out from tokens at today's prices.">
                <div className="overflow-x-auto">
                  <table className="text-xs w-full">
                    <thead><tr className="border-b border-border">
                      <Th>When</Th><Th>Choom</Th><Th>What</Th><Th>Model</Th><Th right>Prompt</Th><Th right>From cache</Th><Th right>Written to cache</Th><Th right>Reply</Th><Th right>Rounds</Th><Th right>Took</Th><Th right>Cost</Th>
                    </tr></thead>
                    <tbody>
                      {report.recent.slice(0, recentShown).map(r => (
                        <tr key={r.id} className="border-b border-border/50">
                          <Td>{when(r.at)}</Td>
                          <Td><span className="flex items-center gap-1.5"><Dot color={choomColor(r.choomName)} />{r.choomName}</span></Td>
                          <Td>{KIND_LABEL[r.source] || r.source}</Td>
                          <Td className="font-mono">{shortModel(r.model)}</Td>
                          <Td right>{tokens(r.promptTokens)}</Td>
                          <Td right>{r.cachedTokens === null ? '—' : pct(r.cachedTokens, r.promptTokens)}</Td>
                          <Td right>{r.cacheWriteTokens === null ? '—' : tokens(r.cacheWriteTokens)}</Td>
                          <Td right>{tokens(r.completionTokens)}</Td>
                          <Td right>{r.iterations}</Td>
                          <Td right>{r.durationMs ? `${Math.round(r.durationMs / 1000)} s` : '—'}</Td>
                          <Td right className="font-medium">{r.kind === 'local' ? 'free' : `${r.estimated ? '~' : ''}${usd(r.usd)}`}</Td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {report.recent.length > recentShown && (
                  <button onClick={() => setRecentShown(n => n + 50)} className="mt-2 text-xs text-muted-foreground hover:text-foreground underline underline-offset-2">Show 50 more</button>
                )}
              </Section>
            </>
          )}
        </div>
      </ScrollArea>
    </div>
  );
}
