/**
 * Keeps a Choom's Claude prompt cache alive between Donny's messages (2026-12-29).
 *
 * Her prompt (tools, system prompt, the saved chat) is ~100k tokens. Cached for an
 * hour it is read back at 1/20 of the input price, but a message more than an hour
 * after the last one wrote all of it again at twice the price: Dec 24-29, 15 such
 * "first message after a while" turns were 40% of Genesis's Claude spend ($13.88 of
 * $34.52). A read restarts the hour, so a request that only reads the cache
 * (max_tokens 0: no reply, no output billed) shortly before the hour runs out keeps
 * it warm for ~1/40 of what writing it again costs. On this week's turns: ~$0.76 of
 * these would have saved ~$12.
 *
 * The Anthropic client hands over each request that went through (rememberWarmRequest,
 * newest per chat wins). Once a minute, every chat whose newest request (real or
 * keep-alive) started PING_AFTER_MS ago gets one keep-alive. A chat is let go:
 *   - KEEP_FOR_MS after her last real request in it,
 *   - when its history window has moved on (historyWindowStart, lib/chat-shared.ts):
 *     her next message is sent with a different history, so the old one is no use,
 *   - when a keep-alive finds the cache gone and has to write it (it stops paying), or
 *   - when the API refuses one.
 * Each keep-alive is a TokenUsage row (source 'cache-keepalive') and one log line.
 * Held in memory only (globalThis, so a dev reload keeps it); a restart forgets it,
 * which only means the next message writes the cache once.
 */
import { callCost, priceKind } from './model-prices';
import type { CacheKeepAliveOwner } from './types';

/** Lifetime of an hour's mark, measured from the start of the request that read or wrote it. */
export const PING_AFTER_MS = 55 * 60_000;
/** How long after her last real message her cache is kept warm (covers a night: ~23:00 to ~07:00). */
export const KEEP_FOR_MS = 12 * 60 * 60_000;
const CHECK_EVERY_MS = 60_000;
/** A keep-alive that writes more than this share of what it sends found the cache gone. */
const GONE_IF_WRITTEN_SHARE = 0.2;

export interface WarmRequest extends CacheKeepAliveOwner {
  model: string;
  url: string;
  headers: Record<string, string>;
  /** The keep-alive body (keepAliveBody in lib/anthropic-client.ts). */
  body: Record<string, unknown>;
  /** Start of the real request it came from. */
  startedAt: number;
}

interface Held extends WarmRequest {
  /** Start of the newest request that read or wrote this cache (real or keep-alive). */
  lastStart: number;
  /** Start of her newest real request in this chat. */
  lastRealStart: number;
  pings: number;
}

interface KeepAliveState {
  held: Map<string, Held>;
  timer?: ReturnType<typeof setInterval>;
  busy: boolean;
}

const g = globalThis as unknown as { __choomCacheKeepAlive?: KeepAliveState };
const state: KeepAliveState = g.__choomCacheKeepAlive ?? (g.__choomCacheKeepAlive = { held: new Map(), busy: false });

const keyOf = (w: CacheKeepAliveOwner) => `${w.choomId}:${w.chatId}`;

/** Called by the Anthropic client for each request that went through with an hour's marks. */
export function rememberWarmRequest(w: WarmRequest): void {
  const key = keyOf(w);
  const before = state.held.get(key);
  state.held.set(key, {
    ...w,
    lastStart: Math.max(w.startedAt, before?.lastStart ?? 0),
    lastRealStart: w.startedAt,
    pings: 0,
  });
  ensureTimer();
}

/** Tests and the status line: what is held now. */
export function heldWarmRequests(): Array<Pick<Held, 'choomName' | 'chatId' | 'model' | 'lastStart' | 'lastRealStart' | 'pings'>> {
  return [...state.held.values()].map(({ choomName, chatId, model, lastStart, lastRealStart, pings }) => ({ choomName, chatId, model, lastStart, lastRealStart, pings }));
}

/** Tests only. */
export function forgetWarmRequests(): void {
  state.held.clear();
  if (state.timer) clearInterval(state.timer);
  state.timer = undefined;
}

function ensureTimer(): void {
  if (state.timer || process.env.NODE_ENV === 'test') return;
  state.timer = setInterval(() => { void keepWarm(); }, CHECK_EVERY_MS);
  // Never hold the process open for this
  (state.timer as { unref?: () => void }).unref?.();
}

interface KeepAliveDeps {
  now: () => number;
  fetch: (url: string, init: RequestInit) => Promise<Response>;
  /** True while the chat's history window still starts where the cached one did. */
  windowStillThere: (chatId: string, windowStart: number) => Promise<boolean>;
  record: (h: Held, usage: AnthropicUsage, costUsd: number | null, costSource: string) => Promise<void>;
  log: (line: string) => void;
}

interface AnthropicUsage {
  input_tokens?: number;
  output_tokens?: number;
  cache_read_input_tokens?: number;
  cache_creation_input_tokens?: number;
  cache_creation?: { ephemeral_5m_input_tokens?: number; ephemeral_1h_input_tokens?: number };
}

const defaultDeps: KeepAliveDeps = {
  now: () => Date.now(),
  fetch: (url, init) => fetch(url, init),
  windowStillThere: async (chatId, windowStart) => {
    const [{ default: prisma }, { historyWindowStart }] = await Promise.all([import('./db'), import('./chat-shared')]);
    return historyWindowStart(await prisma.message.count({ where: { chatId } })) === windowStart;
  },
  record: async (h, u, costUsd, costSource) => {
    const { default: prisma } = await import('./db');
    const read = u.cache_read_input_tokens || 0;
    const wrote = u.cache_creation_input_tokens || 0;
    const prompt = (u.input_tokens || 0) + read + wrote;
    await prisma.tokenUsage.create({
      data: {
        choomId: h.choomId,
        choomName: h.choomName,
        chatId: h.chatId,
        model: h.model,
        provider: h.providerId || 'anthropic',
        endpoint: h.url.replace(/\/v1\/messages$/, ''),
        promptTokens: prompt,
        completionTokens: u.output_tokens || 0,
        totalTokens: prompt + (u.output_tokens || 0),
        cachedPromptTokens: read,
        cacheWriteTokens: wrote,
        cacheWrite1hTokens: u.cache_creation?.ephemeral_1h_input_tokens || 0,
        costUsd,
        costSource,
        iterations: 1,
        toolCalls: 0,
        source: 'cache-keepalive',
      },
    });
  },
  log: (line) => console.log(line),
};

const fmt = (n: number) => n.toLocaleString('en-US');
const ago = (ms: number) => `${Math.round(ms / 60_000)} min`;

/** One pass: a keep-alive for each held cache whose hour is nearly up. Returns how many were sent. */
export async function keepWarm(deps: KeepAliveDeps = defaultDeps): Promise<number> {
  if (state.busy) return 0;
  state.busy = true;
  let sent = 0;
  try {
    for (const [key, h] of [...state.held]) {
      const now = deps.now();
      if (now - h.lastRealStart > KEEP_FOR_MS) {
        state.held.delete(key);
        deps.log(`   🔥 Cache keep-alive: let ${h.choomName}'s go (${Math.round(KEEP_FOR_MS / 3_600_000)} h since her last message, ${h.pings} kept it)`);
        continue;
      }
      if (now - h.lastStart < PING_AFTER_MS) continue;
      if (now - h.lastStart > 60 * 60_000) {
        // Its hour has already run out (the Mac slept, say): a keep-alive would only write it again
        state.held.delete(key);
        deps.log(`   🔥 Cache keep-alive: ${h.choomName}'s ran out unseen (${ago(now - h.lastStart)}), let go`);
        continue;
      }
      let stillThere = true;
      try { stillThere = await deps.windowStillThere(h.chatId, h.windowStart); } catch { /* keep it; the read below tells */ }
      if (!stillThere) {
        state.held.delete(key);
        deps.log(`   🔥 Cache keep-alive: ${h.choomName}'s history has moved on (window step), let go`);
        continue;
      }
      const started = deps.now();
      let res: Response;
      try {
        res = await deps.fetch(h.url, { method: 'POST', headers: h.headers, body: JSON.stringify(h.body), signal: AbortSignal.timeout(60_000) });
      } catch (e) {
        // A network blip: try again next pass (its hour has ~5 minutes left)
        deps.log(`   ⚠️ Cache keep-alive for ${h.choomName} failed: ${e instanceof Error ? e.message : e}`);
        continue;
      }
      if (!res.ok) {
        state.held.delete(key);
        deps.log(`   ⚠️ Cache keep-alive for ${h.choomName}: Anthropic answered ${res.status} (${(await res.text().catch(() => '')).slice(0, 200)}), let go`);
        continue;
      }
      sent++;
      const data = await res.json().catch(() => ({})) as { usage?: AnthropicUsage };
      const u = data.usage || {};
      const read = u.cache_read_input_tokens || 0;
      const wrote = u.cache_creation_input_tokens || 0;
      const prompt = (u.input_tokens || 0) + read + wrote;
      const cost = callCost(
        { promptTokens: prompt, completionTokens: u.output_tokens || 0, cachedTokens: read, cacheWriteTokens: wrote, cacheWrite1hTokens: u.cache_creation?.ephemeral_1h_input_tokens || 0 },
        { model: h.model, kind: priceKind(h.url) },
      );
      const usd = cost.usd !== null ? ` — $${cost.usd.toFixed(4)}` : '';
      await deps.record(h, u, cost.usd, cost.source).catch((e) => deps.log(`   ⚠️ [TokenUsage] keep-alive write failed: ${e instanceof Error ? e.message : e}`));
      if (prompt > 0 && wrote > GONE_IF_WRITTEN_SHARE * prompt) {
        state.held.delete(key);
        deps.log(`   🔥 Cache keep-alive: ${h.choomName}'s cache was gone, ${fmt(wrote)} tokens written again${usd}; let go`);
        continue;
      }
      h.lastStart = started;
      h.pings++;
      deps.log(`   🔥 Cache keep-alive: ${h.choomName} (${h.model}) read ${fmt(read)} of ${fmt(prompt)} tokens, ${ago(started - h.lastRealStart)} after her last message${usd}`);
    }
  } finally {
    state.busy = false;
  }
  return sent;
}

// A dev reload loads this file again: put the timer back on the new keepWarm
if (state.timer) {
  clearInterval(state.timer);
  state.timer = undefined;
  if (state.held.size > 0) ensureTimer();
}
