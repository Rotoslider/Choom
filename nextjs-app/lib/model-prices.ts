/**
 * Model prices, and what each model call cost (2026-12-24, Donny: "show cost per Choom
 * and how it's broken out"; "have it double check the prices").
 *
 * Prices are USD per million tokens. They come from two public sources, checked at most
 * once a day (when a cost is worked out or the usage page opens, or by its "Check prices
 * now" button):
 *  - Anthropic has no price API, so its pricing page is read as markdown
 *    (ANTHROPIC_PRICING_URL) and the "Model pricing" table parsed.
 *  - OpenRouter's model list (OPENROUTER_MODELS_URL, public, no key) gives USD per token
 *    for every model it serves, the Claude models included, which backs up the Anthropic
 *    page if that table ever changes shape.
 * Local models (LM Studio) cost nothing. Everything is saved to data/model-prices.json:
 * when each source was last checked, whether it worked, and a log of price changes.
 * BUILT_IN covers the Chooms' models until the first check succeeds.
 *
 * OpenRouter also sends what it charged with every reply (usage.cost); that figure beats
 * the list price, since OpenRouter routes a model to different hosts at different prices.
 */
import fs from 'fs';
import path from 'path';
import { isLocalEndpoint } from './stream-timeouts';

export interface ModelPrice {
  input: number;
  output: number;
  /** Cache hits and refreshes. */
  cacheRead?: number;
  /** Writing to the cache for 5 minutes (Anthropic: 1.25x input) and for an hour (2x). */
  cacheWrite5m?: number;
  cacheWrite1h?: number;
  /** A higher price for long prompts (Claude Haiku 5.5 past 100,000 tokens). */
  over?: { promptTokens: number; price: ModelPrice };
}

export type PriceKind = 'anthropic' | 'openrouter' | 'local' | 'other';

export interface SourceState {
  checkedAt: string | null;
  ok: boolean;
  error?: string;
  count: number;
  models: Record<string, ModelPrice>;
}

export interface PriceChange {
  at: string;
  source: 'anthropic' | 'openrouter';
  model: string;
  field: string;
  from: number | null;
  to: number | null;
}

export interface PriceFile {
  anthropic: SourceState;
  openrouter: SourceState;
  changes: PriceChange[];
}

export const ANTHROPIC_PRICING_URL = 'https://platform.claude.com/docs/en/about-claude/pricing.md';
export const OPENROUTER_MODELS_URL = 'https://openrouter.ai/api/v1/models';
export const PRICE_MAX_AGE_MS = 24 * 60 * 60 * 1000;
const MAX_CHANGES = 300;

/** Read Dec 24 2026 from both sources; used until the first check works. */
export const BUILT_IN: Record<PriceKind, Record<string, ModelPrice>> = {
  anthropic: {
    'claude-opus-5-6': { input: 4, cacheWrite5m: 5, cacheWrite1h: 8, cacheRead: 0.2, output: 20 },
    'claude-opus-5-5': { input: 4, cacheWrite5m: 5, cacheWrite1h: 8, cacheRead: 0.2, output: 20 },
    'claude-sonnet-5-6': { input: 2, cacheWrite5m: 2.5, cacheWrite1h: 4, cacheRead: 0.1, output: 10 },
    'claude-sonnet-5-5': { input: 2, cacheWrite5m: 2.5, cacheWrite1h: 4, cacheRead: 0.1, output: 10 },
    'claude-fable-5-2': { input: 8, cacheWrite5m: 10, cacheWrite1h: 16, cacheRead: 0.2, output: 40 },
    'claude-haiku-5-5': {
      input: 0.1, cacheWrite5m: 0.125, cacheWrite1h: 0.2, cacheRead: 0.01, output: 0.5,
      over: { promptTokens: 100_000, price: { input: 0.5, cacheWrite5m: 0.625, cacheWrite1h: 1, cacheRead: 0.05, output: 2.5 } },
    },
  },
  openrouter: {
    'deepseek/deepseek-v4.1-flash-1214': { input: 0.02, output: 0.1, cacheRead: 0.018 },
    'deepseek/deepseek-v4.1-flash-1017': { input: 0.098, output: 0.294, cacheRead: 0.0029 },
    'deepseek/deepseek-v4.1-flash': { input: 0.13, output: 0.59, cacheRead: 0.002 },
    'qwen/qwen4-35b-a3b': { input: 0.02, output: 0.15 },
  },
  local: {},
  other: {},
};

// ---------------------------------------------------------------------------
// Which price list a call belongs to
// ---------------------------------------------------------------------------

export function priceKind(endpoint?: string | null, providerId?: string | null): PriceKind {
  const ep = (endpoint || '').toLowerCase();
  if (ep.includes('api.anthropic.com')) return 'anthropic';
  if (ep.includes('openrouter.ai')) return 'openrouter';
  if (!ep) return providerId && providerId !== 'local' ? 'other' : 'local';
  return isLocalEndpoint(ep) ? 'local' : 'other';
}

/** "Claude Opus 5.5" → "claude-opus-5-5"; footnotes, links and notes in brackets dropped. */
export function anthropicIdFromName(name: string): string {
  return name
    .replace(/<sup>.*?<\/sup>/g, '')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\([^)]*\)/g, ' ')
    .trim()
    .toLowerCase()
    .replace(/[.\s]+/g, '-')
    .replace(/-+/g, '-')
    .replace(/-$/, '');
}

function dollars(cell: string): number | null {
  const m = cell.replace(/<sup>.*?<\/sup>/g, '').match(/\$\s*([\d,]*\.?\d+)/);
  if (!m) return null;
  const v = Number(m[1].replace(/,/g, ''));
  return Number.isFinite(v) && v >= 0 ? v : null;
}

/**
 * The "Model pricing" table of Anthropic's pricing page: Model | Base input | 5m cache
 * writes | 1h cache writes | Cache hits and refreshes | Output. Throws if the table is
 * missing or has changed shape, so a bad parse never replaces good prices.
 */
export function parseAnthropicPricing(markdown: string): Record<string, ModelPrice> {
  const lines = markdown.split('\n');
  const header = lines.findIndex(l => /^\|\s*Model\s*\|/i.test(l) && /base input/i.test(l) && /5m cache/i.test(l) && /1h cache/i.test(l) && /cache hits/i.test(l) && /output/i.test(l));
  if (header < 0) throw new Error('Anthropic pricing page: the model price table was not found');
  const cols = lines[header].split('|').slice(1, -1).map(c => c.trim().toLowerCase());
  const at = (re: RegExp) => cols.findIndex(c => re.test(c));
  const ix = { input: at(/base input/), w5: at(/5m cache/), w1: at(/1h cache/), read: at(/cache hits/), output: at(/output/) };
  if (Object.values(ix).some(i => i < 1)) throw new Error('Anthropic pricing page: unexpected table columns');
  const out: Record<string, ModelPrice> = {};
  for (const line of lines.slice(header + 2)) {
    if (!line.startsWith('|')) break;
    const cells = line.split('|').slice(1, -1).map(c => c.trim());
    const name = cells[0] || '';
    if (!/^claude\b/i.test(name)) continue;
    const price: ModelPrice = {
      input: dollars(cells[ix.input] || '') ?? NaN,
      cacheWrite5m: dollars(cells[ix.w5] || '') ?? undefined,
      cacheWrite1h: dollars(cells[ix.w1] || '') ?? undefined,
      cacheRead: dollars(cells[ix.read] || '') ?? undefined,
      output: dollars(cells[ix.output] || '') ?? NaN,
    };
    if (!Number.isFinite(price.input) || !Number.isFinite(price.output)) continue;
    const id = anthropicIdFromName(name);
    const over = name.match(/prompts over ([\d,]+) tokens/i);
    if (over) {
      const base = out[id];
      if (base) base.over = { promptTokens: Number(over[1].replace(/,/g, '')), price };
      continue;
    }
    if (!out[id]) out[id] = price;
  }
  if (Object.keys(out).length < 5) throw new Error(`Anthropic pricing page: only ${Object.keys(out).length} models read`);
  return out;
}

/** OpenRouter's /models list: USD per token as strings → USD per million tokens. */
export function parseOpenRouterModels(json: unknown): Record<string, ModelPrice> {
  const data = (json as { data?: Array<{ id?: string; pricing?: Record<string, string> }> })?.data;
  if (!Array.isArray(data)) throw new Error('OpenRouter models: no data list');
  const perM = (v: string | undefined) => {
    if (v === undefined || v === null || v === '') return undefined;
    const n = Number(v);
    return Number.isFinite(n) && n >= 0 ? Math.round(n * 1e6 * 1e6) / 1e6 : undefined;
  };
  const out: Record<string, ModelPrice> = {};
  for (const m of data) {
    if (!m?.id || !m.pricing) continue;
    const input = perM(m.pricing.prompt);
    const output = perM(m.pricing.completion);
    if (input === undefined || output === undefined) continue; // "-1" = priced per request by a router
    out[m.id] = {
      input, output,
      ...(perM(m.pricing.input_cache_read) !== undefined && { cacheRead: perM(m.pricing.input_cache_read) }),
      ...(perM(m.pricing.input_cache_write) !== undefined && { cacheWrite5m: perM(m.pricing.input_cache_write) }),
      ...(perM(m.pricing.input_cache_write_1h) !== undefined && { cacheWrite1h: perM(m.pricing.input_cache_write_1h) }),
    };
  }
  if (Object.keys(out).length < 20) throw new Error(`OpenRouter models: only ${Object.keys(out).length} priced models`);
  return out;
}

// ---------------------------------------------------------------------------
// The saved file
// ---------------------------------------------------------------------------

const emptySource = (): SourceState => ({ checkedAt: null, ok: false, count: 0, models: {} });

function pricesPath(): string {
  return path.join(process.cwd(), 'data', 'model-prices.json');
}

type Store = { file: PriceFile; readAt: number; mtime: number };
const g = globalThis as unknown as { __choomPrices?: Store; __choomPriceCheck?: Promise<PriceFile> };

export function loadPrices(): PriceFile {
  const p = pricesPath();
  const now = Date.now();
  if (g.__choomPrices && now - g.__choomPrices.readAt < 60_000) return g.__choomPrices.file;
  let file: PriceFile = { anthropic: emptySource(), openrouter: emptySource(), changes: [] };
  let mtime = 0;
  try {
    mtime = fs.statSync(p).mtimeMs;
    if (g.__choomPrices && g.__choomPrices.mtime === mtime) {
      g.__choomPrices.readAt = now;
      return g.__choomPrices.file;
    }
    const raw = JSON.parse(fs.readFileSync(p, 'utf-8')) as Partial<PriceFile>;
    file = { anthropic: raw.anthropic || emptySource(), openrouter: raw.openrouter || emptySource(), changes: raw.changes || [] };
  } catch { /* no file yet: built-in prices */ }
  g.__choomPrices = { file, readAt: now, mtime };
  return file;
}

function savePrices(file: PriceFile): void {
  const p = pricesPath();
  fs.mkdirSync(path.dirname(p), { recursive: true });
  const tmp = `${p}.tmp-${process.pid}`;
  fs.writeFileSync(tmp, JSON.stringify(file, null, 1));
  fs.renameSync(tmp, p);
  g.__choomPrices = undefined;
}

const FIELDS: (keyof Omit<ModelPrice, 'over'>)[] = ['input', 'output', 'cacheRead', 'cacheWrite5m', 'cacheWrite1h'];

/** Price changes for models in both the old and the new list (new and dropped models aren't changes). */
export function diffPrices(source: 'anthropic' | 'openrouter', before: Record<string, ModelPrice>, after: Record<string, ModelPrice>, at: string): PriceChange[] {
  const changes: PriceChange[] = [];
  for (const [model, b] of Object.entries(before)) {
    const a = after[model];
    if (!a) continue;
    for (const f of FIELDS) {
      const from = b[f] ?? null;
      const to = a[f] ?? null;
      if (from !== to) changes.push({ at, source, model, field: f, from, to });
    }
  }
  return changes;
}

async function fetchText(url: string): Promise<string> {
  const r = await fetch(url, { headers: { 'User-Agent': 'choom-price-check' }, signal: AbortSignal.timeout(20_000) });
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return r.text();
}

/** Check both sources now. A source that fails keeps its last good prices. */
export async function checkPrices(): Promise<PriceFile> {
  const file = loadPrices();
  const at = new Date().toISOString();
  const next: PriceFile = JSON.parse(JSON.stringify(file));
  const run = async (source: 'anthropic' | 'openrouter', get: () => Promise<Record<string, ModelPrice>>) => {
    try {
      const models = await get();
      const old = file[source];
      if (old.ok || Object.keys(old.models).length) next.changes.push(...diffPrices(source, old.models, models, at));
      next[source] = { checkedAt: at, ok: true, count: Object.keys(models).length, models };
    } catch (err) {
      next[source] = { ...file[source], checkedAt: at, ok: false, error: err instanceof Error ? err.message : String(err) };
    }
  };
  await Promise.all([
    run('anthropic', async () => parseAnthropicPricing(await fetchText(ANTHROPIC_PRICING_URL))),
    run('openrouter', async () => parseOpenRouterModels(JSON.parse(await fetchText(OPENROUTER_MODELS_URL)))),
  ]);
  next.changes = next.changes.slice(-MAX_CHANGES);
  savePrices(next);
  const changed = next.changes.length - file.changes.length;
  console.log(`   💲 Prices checked: Anthropic ${next.anthropic.ok ? `${next.anthropic.count} models` : `failed (${next.anthropic.error})`}, OpenRouter ${next.openrouter.ok ? `${next.openrouter.count} models` : `failed (${next.openrouter.error})`}${changed > 0 ? `, ${changed} price change(s)` : ''}`);
  return next;
}

/** Check in the background when the last check is older than a day (one check at a time). */
export function refreshPricesIfStale(now = Date.now()): Promise<PriceFile> | null {
  const file = loadPrices();
  const last = Math.min(...[file.anthropic.checkedAt, file.openrouter.checkedAt].map(t => (t ? Date.parse(t) : 0)));
  if (now - last < PRICE_MAX_AGE_MS) return null;
  if (!g.__choomPriceCheck) {
    g.__choomPriceCheck = checkPrices()
      .catch(err => { console.warn('   💲 Price check failed:', err instanceof Error ? err.message : err); return loadPrices(); })
      .finally(() => { g.__choomPriceCheck = undefined; });
  }
  return g.__choomPriceCheck;
}

// ---------------------------------------------------------------------------
// Looking up a model's price
// ---------------------------------------------------------------------------

export interface FoundPrice {
  price: ModelPrice;
  /** Where the price came from: "Anthropic pricing page", "OpenRouter", "built-in (Dec 24 2026)". */
  from: string;
}

function lookup(models: Record<string, ModelPrice>, ids: string[]): ModelPrice | undefined {
  for (const id of ids) if (models[id]) return models[id];
  return undefined;
}

export function findPrice(model: string, kind: PriceKind, file: PriceFile = loadPrices()): FoundPrice | null {
  if (kind === 'local') return { price: { input: 0, output: 0 }, from: 'local (free)' };
  if (kind === 'anthropic') {
    const bare = model.replace(/^anthropic\//, '');
    const ids = [bare, bare.replace(/-\d{8}$/, ''), bare.replace(/-latest$/, '')];
    const fromPage = lookup(file.anthropic.models, ids);
    if (fromPage) return { price: fromPage, from: 'Anthropic pricing page' };
    const orIds = ids.map(id => 'anthropic/' + id.replace(/-(\d+)-(\d+)$/, '-$1.$2'));
    const fromOR = lookup(file.openrouter.models, orIds);
    if (fromOR) return { price: fromOR, from: 'OpenRouter (Claude list price)' };
    const builtIn = lookup(BUILT_IN.anthropic, ids);
    return builtIn ? { price: builtIn, from: 'built-in (Dec 24 2026)' } : null;
  }
  if (kind === 'openrouter') {
    const ids = [model, model.replace(/:[a-z]+$/, '')];
    const fromOR = lookup(file.openrouter.models, ids);
    if (fromOR) return { price: fromOR, from: 'OpenRouter' };
    const builtIn = lookup(BUILT_IN.openrouter, ids);
    return builtIn ? { price: builtIn, from: 'built-in (Dec 24 2026)' } : null;
  }
  return null;
}

// ---------------------------------------------------------------------------
// What a call cost
// ---------------------------------------------------------------------------

export interface CallTokens {
  promptTokens: number;
  completionTokens: number;
  /** Prompt tokens read from the cache. */
  cachedTokens: number;
  /** Prompt tokens written to the cache, and the part written for an hour. */
  cacheWriteTokens: number;
  cacheWrite1hTokens: number;
}

export interface CostParts {
  /** Fresh prompt tokens (not cached, not written to the cache). */
  input: number;
  cacheWrite: number;
  cacheRead: number;
  output: number;
}

export interface CallCost {
  usd: number | null;
  /** provider: the provider's own figure; prices: from the price list; free: a local model; unknown: no price. */
  source: 'provider' | 'prices' | 'free' | 'unknown';
  parts: CostParts | null;
  /** What the same tokens would have cost with no prompt cache. */
  uncachedUsd: number | null;
}

const ZERO_PARTS: CostParts = { input: 0, cacheWrite: 0, cacheRead: 0, output: 0 };

/** The list-price split of one call's tokens. */
export function priceParts(t: CallTokens, price: ModelPrice): { parts: CostParts; uncachedUsd: number } {
  const p = price.over && t.promptTokens > price.over.promptTokens ? price.over.price : price;
  const write = Math.max(0, t.cacheWriteTokens);
  const write1h = Math.min(write, Math.max(0, t.cacheWrite1hTokens));
  const read = Math.max(0, t.cachedTokens);
  const fresh = Math.max(0, t.promptTokens - read - write);
  const M = 1_000_000;
  const parts: CostParts = {
    input: (fresh * p.input) / M,
    cacheWrite: ((write - write1h) * (p.cacheWrite5m ?? p.input) + write1h * (p.cacheWrite1h ?? p.cacheWrite5m ?? p.input)) / M,
    cacheRead: (read * (p.cacheRead ?? p.input)) / M,
    output: (t.completionTokens * p.output) / M,
  };
  return { parts, uncachedUsd: (t.promptTokens * p.input + t.completionTokens * p.output) / M };
}

export function sumParts(p: CostParts): number {
  return p.input + p.cacheWrite + p.cacheRead + p.output;
}

/**
 * One call's cost. providerUsd (OpenRouter's usage.cost) wins when given; the parts are
 * then the list-price split scaled to it, so they still add up to what was charged.
 */
export function callCost(t: CallTokens, who: { model: string; kind: PriceKind }, providerUsd: number | null = null, file?: PriceFile): CallCost {
  if (who.kind === 'local') return { usd: 0, source: 'free', parts: { ...ZERO_PARTS }, uncachedUsd: 0 };
  const found = findPrice(who.model, who.kind, file);
  const listed = found ? priceParts(t, found.price) : null;
  if (providerUsd !== null && Number.isFinite(providerUsd)) {
    let parts = listed?.parts ?? null;
    if (parts) {
      const sum = sumParts(parts);
      parts = sum > 0
        ? { input: parts.input * providerUsd / sum, cacheWrite: parts.cacheWrite * providerUsd / sum, cacheRead: parts.cacheRead * providerUsd / sum, output: parts.output * providerUsd / sum }
        : parts;
    }
    return { usd: providerUsd, source: 'provider', parts, uncachedUsd: listed?.uncachedUsd ?? null };
  }
  if (!listed) return { usd: null, source: 'unknown', parts: null, uncachedUsd: null };
  return { usd: sumParts(listed.parts), source: 'prices', parts: listed.parts, uncachedUsd: listed.uncachedUsd };
}
