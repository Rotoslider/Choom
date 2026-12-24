/**
 * The usage page's cost report (app/usage, GET /api/token-usage?action=costs), 2026-12-24.
 *
 * Rows written since Dec 24 2026 carry what they cost (TokenUsage.costUsd, each call
 * priced at its own model in lib/agentic-loop.ts). Older rows are worked out here from
 * their tokens at today's prices and marked estimated. For Claude rows from Nov 4 2026
 * on (automatic prompt caching, 2a2ae8a) the uncached part of a prompt was written to
 * the cache at 1.25x, so it is priced that way; before that there was no caching.
 */
import {
  callCost, findPrice, priceKind, sumParts, loadPrices,
  type CostParts, type PriceFile, type PriceKind, type ModelPrice, type PriceChange, type SourceState,
} from './model-prices';

export interface UsageRow {
  id: string;
  choomId: string;
  choomName: string;
  model: string;
  provider: string;
  endpoint: string | null;
  promptTokens: number;
  completionTokens: number;
  cachedPromptTokens: number | null;
  cacheWriteTokens: number | null;
  cacheWrite1hTokens: number | null;
  costUsd: number | null;
  costSource: string | null;
  iterations: number;
  toolCalls: number;
  durationMs: number | null;
  source: string;
  timestamp: Date;
}

export const ANTHROPIC_AUTO_CACHE_SINCE = Date.parse('2026-11-04T00:00:00-07:00');

export interface RowCost {
  usd: number | null;
  /** True when worked out here from tokens (no cost was recorded with the row). */
  estimated: boolean;
  parts: CostParts | null;
  /** The same tokens with no prompt cache. */
  uncachedUsd: number | null;
  kind: PriceKind;
}

const ZERO: CostParts = { input: 0, cacheWrite: 0, cacheRead: 0, output: 0 };

function scaled(parts: CostParts, to: number): CostParts {
  const sum = sumParts(parts);
  if (sum <= 0) return parts;
  const k = to / sum;
  return { input: parts.input * k, cacheWrite: parts.cacheWrite * k, cacheRead: parts.cacheRead * k, output: parts.output * k };
}

export function rowCost(r: UsageRow, file: PriceFile): RowCost {
  const kind = priceKind(r.endpoint, r.provider);
  const cached = r.cachedPromptTokens ?? 0;
  const write = r.cacheWriteTokens
    ?? (kind === 'anthropic' && r.timestamp.getTime() >= ANTHROPIC_AUTO_CACHE_SINCE ? Math.max(0, r.promptTokens - cached) : 0);
  const listed = callCost({
    promptTokens: r.promptTokens, completionTokens: r.completionTokens,
    cachedTokens: cached, cacheWriteTokens: write, cacheWrite1hTokens: r.cacheWrite1hTokens ?? 0,
  }, { model: r.model, kind }, null, file);
  if (r.costUsd !== null && r.costUsd !== undefined) {
    return { usd: r.costUsd, estimated: false, parts: listed.parts ? scaled(listed.parts, r.costUsd) : null, uncachedUsd: listed.uncachedUsd, kind };
  }
  return { usd: listed.usd, estimated: kind !== 'local' && listed.usd !== null, parts: listed.parts, uncachedUsd: listed.uncachedUsd, kind };
}

export interface Agg {
  usd: number;
  /** Of usd, the part worked out from tokens rather than recorded. */
  estimatedUsd: number;
  /** Requests with no price at all (a cloud model the price lists don't have). */
  unpriced: number;
  requests: number;
  promptTokens: number;
  cachedTokens: number;
  cacheWriteTokens: number;
  completionTokens: number;
  parts: CostParts;
  uncachedUsd: number;
}

const agg = (): Agg => ({ usd: 0, estimatedUsd: 0, unpriced: 0, requests: 0, promptTokens: 0, cachedTokens: 0, cacheWriteTokens: 0, completionTokens: 0, parts: { ...ZERO }, uncachedUsd: 0 });

function add(a: Agg, r: UsageRow, c: RowCost): void {
  a.requests++;
  a.promptTokens += r.promptTokens;
  a.cachedTokens += r.cachedPromptTokens ?? 0;
  a.cacheWriteTokens += r.cacheWriteTokens ?? 0;
  a.completionTokens += r.completionTokens;
  if (c.usd === null) { a.unpriced++; return; }
  a.usd += c.usd;
  if (c.estimated) a.estimatedUsd += c.usd;
  if (c.parts) for (const k of Object.keys(ZERO) as (keyof CostParts)[]) a.parts[k] += c.parts[k];
  a.uncachedUsd += c.uncachedUsd ?? c.usd;
}

export interface ChoomReport extends Agg {
  id: string;
  name: string;
  byKind: Record<string, Agg>;
  byModel: Record<string, Agg & { kind: PriceKind }>;
}

export interface ModelInUse {
  model: string;
  kind: PriceKind;
  price: ModelPrice | null;
  from: string | null;
  requests: number;
  usd: number;
}

export interface RecentRow {
  id: string;
  at: string;
  choomName: string;
  source: string;
  model: string;
  kind: PriceKind;
  promptTokens: number;
  cachedTokens: number | null;
  cacheWriteTokens: number | null;
  completionTokens: number;
  usd: number | null;
  estimated: boolean;
  costSource: string | null;
  iterations: number;
  toolCalls: number;
  durationMs: number | null;
}

export interface CostReport {
  totals: Agg;
  /** Days covered from the first row to now, for "at this pace". */
  days: number;
  chooms: ChoomReport[];
  daily: Array<{ date: string; total: number; byChoom: Record<string, number> }>;
  models: ModelInUse[];
  recent: RecentRow[];
  prices: {
    anthropic: Omit<SourceState, 'models'>;
    openrouter: Omit<SourceState, 'models'>;
    /** Price changes for the models in this report, newest first. */
    changes: PriceChange[];
  };
}

/** YYYY-MM-DD in the server's time zone (the Mac's, so days end at Donny's midnight). */
export function localDay(d: Date): string {
  return d.toLocaleDateString('en-CA');
}

export function buildCostReport(rows: UsageRow[], opts: { from: Date; now?: Date; recent?: number; file?: PriceFile }): CostReport {
  const file = opts.file ?? loadPrices();
  const now = opts.now ?? new Date();
  const totals = agg();
  const chooms = new Map<string, ChoomReport>();
  const daily = new Map<string, { date: string; total: number; byChoom: Record<string, number> }>();
  const models = new Map<string, ModelInUse>();
  const costs = new Map<string, RowCost>();

  for (const r of rows) {
    const c = rowCost(r, file);
    costs.set(r.id, c);
    add(totals, r, c);

    let ch = chooms.get(r.choomId);
    if (!ch) { ch = { id: r.choomId, name: r.choomName, ...agg(), byKind: {}, byModel: {} }; chooms.set(r.choomId, ch); }
    add(ch, r, c);
    add(ch.byKind[r.source] ??= agg(), r, c);
    add(ch.byModel[r.model] ??= { ...agg(), kind: c.kind }, r, c);

    const day = localDay(r.timestamp);
    const d = daily.get(day) ?? { date: day, total: 0, byChoom: {} };
    if (c.usd !== null) {
      d.total += c.usd;
      d.byChoom[r.choomName] = (d.byChoom[r.choomName] ?? 0) + c.usd;
    }
    daily.set(day, d);

    const mk = `${c.kind}:${r.model}`;
    let m = models.get(mk);
    if (!m) {
      const found = findPrice(r.model, c.kind, file);
      m = { model: r.model, kind: c.kind, price: found?.price ?? null, from: found?.from ?? null, requests: 0, usd: 0 };
      models.set(mk, m);
    }
    m.requests++;
    m.usd += c.usd ?? 0;
  }

  const first = rows.reduce((t, r) => Math.min(t, r.timestamp.getTime()), Number.POSITIVE_INFINITY);
  const start = Math.max(opts.from.getTime(), Number.isFinite(first) ? first : now.getTime());
  const days = Math.max(1, (now.getTime() - start) / 86_400_000);

  const recentRows = [...rows].sort((a, b) => b.timestamp.getTime() - a.timestamp.getTime()).slice(0, opts.recent ?? 150);
  const inReport = new Set(rows.map(r => r.model));
  const { models: _a, ...anthropic } = file.anthropic;
  const { models: _o, ...openrouter } = file.openrouter;

  return {
    totals,
    days,
    chooms: [...chooms.values()].sort((a, b) => b.usd - a.usd),
    daily: [...daily.values()].sort((a, b) => a.date.localeCompare(b.date)),
    models: [...models.values()].sort((a, b) => b.usd - a.usd || b.requests - a.requests),
    recent: recentRows.map(r => {
      const c = costs.get(r.id)!;
      return {
        id: r.id, at: r.timestamp.toISOString(), choomName: r.choomName, source: r.source, model: r.model, kind: c.kind,
        promptTokens: r.promptTokens, cachedTokens: r.cachedPromptTokens, cacheWriteTokens: r.cacheWriteTokens,
        completionTokens: r.completionTokens, usd: c.usd, estimated: c.estimated, costSource: r.costSource,
        iterations: r.iterations, toolCalls: r.toolCalls, durationMs: r.durationMs,
      };
    }),
    prices: {
      anthropic,
      openrouter,
      changes: file.changes
        .filter(ch => inReport.has(ch.model) || inReport.has(ch.model.replace(/^anthropic\//, '').replace(/\./g, '-')))
        .slice(-30)
        .reverse(),
    },
  };
}
