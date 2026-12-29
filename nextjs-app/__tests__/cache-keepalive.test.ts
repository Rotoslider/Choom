/**
 * Claude prompt-cache keep-alive (2026-12-29): which requests are kept warm, the
 * keep-alive request itself, when it is sent and when a chat is let go. Also the
 * route's one-lifetime rule and the model-change log line of a Choom save.
 */
import * as fs from 'fs';
import * as path from 'path';
import { AnthropicClient, keepAliveBody, forgetThinking } from '@/lib/anthropic-client';
import { keepWarm, heldWarmRequests, forgetWarmRequests, PING_AFTER_MS, KEEP_FOR_MS } from '@/lib/cache-keepalive';
import { modelChanges } from '@/lib/choom-model-changes';
import type { ChatMessage } from '@/lib/llm-client';
import type { LLMSettings, ToolDefinition } from '@/lib/types';

const TOOLS: ToolDefinition[] = [{
  name: 'get_time',
  description: 'Get the time in a city',
  parameters: { type: 'object', properties: { city: { type: 'string' } }, required: ['city'] },
} as unknown as ToolDefinition];

const CTX = '[Context for this turn, from the app — not something Donny said]\nTime: 9:30\n[End of context]\n\n';
const HISTORY: ChatMessage[] = [
  { role: 'system', content: 'You are Genesis.' },
  { role: 'user', content: 'Good morning' },
  { role: 'assistant', content: 'Morning! The coffee is on.' },
  { role: 'user', content: CTX + 'What is on today?' },
];
const OWNER = { choomId: 'c1', choomName: 'Genesis', chatId: 'chat1', windowStart: 0, providerId: 'anthropic_1' };

function endTurn(): { ok: true; body: { getReader(): unknown } } {
  const events = [
    { type: 'message_start', message: { id: 'm', model: 'claude-sonnet-5-6', usage: { input_tokens: 2 } } },
    { type: 'content_block_start', index: 0, content_block: { type: 'text', text: '' } },
    { type: 'content_block_delta', index: 0, delta: { type: 'text_delta', text: 'Hi.' } },
    { type: 'message_delta', delta: { stop_reason: 'end_turn' }, usage: { output_tokens: 2 } },
  ];
  const bytes = new TextEncoder().encode(events.map(e => `data: ${JSON.stringify(e)}\n\n`).join(''));
  let sent = false;
  return { ok: true, body: { getReader: () => ({ read: async () => (sent ? { done: true } : (sent = true, { done: false, value: bytes })), releaseLock: () => {} }) } };
}

let bodies: Record<string, unknown>[] = [];
beforeEach(() => {
  forgetThinking();
  forgetWarmRequests();
  bodies = [];
  global.fetch = jest.fn(async (_u: unknown, init?: RequestInit) => {
    bodies.push(JSON.parse(String(init?.body)));
    return endTurn();
  }) as unknown as typeof fetch;
});

function client(extra: Partial<LLMSettings> = {}, endpoint = 'https://api.anthropic.com') {
  return new AnthropicClient({ model: 'claude-sonnet-5-6', maxTokens: 32000, promptCacheTtl: '1h', cacheKeepAlive: { ...OWNER }, ...extra } as LLMSettings, 'k', endpoint);
}
async function run(c: AnthropicClient, toolChoice?: 'auto' | 'required' | 'none', tools: ToolDefinition[] = TOOLS) {
  for await (const _ of c.streamChat(HISTORY, tools, undefined, toolChoice)) { /* drain */ }
}

describe('what is kept warm', () => {
  it("a request of hers with an hour's marks and all her tools", async () => {
    await run(client());
    expect(heldWarmRequests()).toEqual([expect.objectContaining({ choomName: 'Genesis', chatId: 'chat1', model: 'claude-sonnet-5-6', pings: 0 })]);
  });
  it.each([
    ['5-minute marks', { promptCacheTtl: '5m' as const }, undefined, 'https://api.anthropic.com'],
    ['no owner (rooms, wake-ups)', { cacheKeepAlive: undefined }, undefined, 'https://api.anthropic.com'],
    ['a forced round (its tools may be narrowed)', {}, 'required' as const, 'https://api.anthropic.com'],
    ['a tools-off round', {}, 'none' as const, 'https://api.anthropic.com'],
    ['a proxy, not Anthropic (no cache marks)', {}, undefined, 'https://openrouter.ai/api'],
  ])('not %s', async (_label, extra, toolChoice, endpoint) => {
    await run(client(extra, endpoint), toolChoice);
    expect(heldWarmRequests()).toEqual([]);
  });
});

describe('keepAliveBody', () => {
  it('the same prefix up to the end of her saved chat, then a short line; no reply, nothing new written', async () => {
    await run(client());
    const real = bodies[0];
    const k = keepAliveBody(real, 1);
    expect(k.max_tokens).toBe(0);
    expect(k.stream).toBe(false);
    expect(k.fallbacks).toBeUndefined();
    expect(k.cache_control).toBeUndefined();
    expect(k.system).toEqual(real.system);
    expect(k.tools).toEqual(real.tools);
    expect(k.thinking).toEqual(real.thinking);
    const msgs = k.messages as Array<{ role: string; content: Array<{ text?: string; cache_control?: unknown }> }>;
    expect(msgs).toHaveLength(3);
    expect(msgs.slice(0, 2)).toEqual((real.messages as unknown[]).slice(0, 2));
    expect(msgs[1].content[0].cache_control).toEqual({ type: 'ephemeral', ttl: '1h' });
    expect(msgs[2]).toEqual({ role: 'user', content: [{ type: 'text', text: '(keep-alive)' }] });
    // the real request is untouched
    expect(real.max_tokens).toBe(32000);
    expect((real.messages as unknown[]).length).toBe(3);
  });
});

describe('keepWarm', () => {
  type Deps = Parameters<typeof keepWarm>[0];
  let t0: number;
  let now: number;
  let sent: Array<{ url: string; body: Record<string, unknown>; headers: Record<string, string> }>;
  let logs: string[];
  let rows: number;
  let usage: Record<string, unknown>;
  let status: number;
  let windowThere: boolean;
  const deps = (): NonNullable<Deps> => ({
    now: () => now,
    fetch: async (url, init) => {
      sent.push({ url, body: JSON.parse(String(init.body)), headers: init.headers as Record<string, string> });
      return { ok: status === 200, status, json: async () => ({ usage }), text: async () => 'refused' } as unknown as Response;
    },
    windowStillThere: async () => windowThere,
    record: async () => { rows++; },
    log: (l) => logs.push(l),
  });

  beforeEach(async () => {
    sent = []; logs = []; rows = 0; status = 200; windowThere = true;
    usage = { input_tokens: 6, cache_read_input_tokens: 98_000, cache_creation_input_tokens: 0, output_tokens: 0 };
    t0 = Date.now();
    await run(client());
    now = t0;
  });

  it('waits while her hour has time left', async () => {
    now = t0 + 30 * 60_000;
    expect(await keepWarm(deps())).toBe(0);
    expect(sent).toHaveLength(0);
  });

  it('reads it again just before the hour runs out, then an hour after that', async () => {
    now = t0 + PING_AFTER_MS + 1000;
    expect(await keepWarm(deps())).toBe(1);
    expect(sent[0].url).toBe('https://api.anthropic.com/v1/messages');
    expect(sent[0].body.max_tokens).toBe(0);
    expect(sent[0].headers['anthropic-beta']).not.toMatch(/server-side-fallback/);
    expect(rows).toBe(1);
    expect(logs[0]).toMatch(/Genesis \(claude-sonnet-5-6\) read 98,000 of 98,006 tokens/);
    now += 30 * 60_000;
    expect(await keepWarm(deps())).toBe(0);
    now += 26 * 60_000;
    expect(await keepWarm(deps())).toBe(1);
    expect(heldWarmRequests()[0].pings).toBe(2);
  });

  it('a new message from her chat starts it over', async () => {
    now = t0 + PING_AFTER_MS + 1000;
    await keepWarm(deps());
    await run(client());
    expect(heldWarmRequests()[0].pings).toBe(0);
  });

  it(`lets go ${KEEP_FOR_MS / 3_600_000} hours after her last message`, async () => {
    let pings = 0;
    for (now = t0 + PING_AFTER_MS + 1000; now < t0 + KEEP_FOR_MS + 2 * 3_600_000; now += 5 * 60_000) pings += await keepWarm(deps());
    expect(pings).toBe(Math.floor(KEEP_FOR_MS / (55 * 60_000)) - 0);
    expect(heldWarmRequests()).toEqual([]);
    expect(logs.at(-1)).toMatch(/let Genesis's go \(12 h since her last message/);
  });

  it('lets go when her history window has moved on', async () => {
    windowThere = false;
    now = t0 + PING_AFTER_MS + 1000;
    expect(await keepWarm(deps())).toBe(0);
    expect(heldWarmRequests()).toEqual([]);
  });

  it('lets go when a keep-alive finds the cache gone (and records what it cost)', async () => {
    usage = { input_tokens: 6, cache_read_input_tokens: 0, cache_creation_input_tokens: 98_000, cache_creation: { ephemeral_1h_input_tokens: 98_000 } };
    now = t0 + PING_AFTER_MS + 1000;
    expect(await keepWarm(deps())).toBe(1);
    expect(rows).toBe(1);
    expect(heldWarmRequests()).toEqual([]);
    expect(logs[0]).toMatch(/cache was gone/);
  });

  it('lets go when Anthropic refuses it', async () => {
    status = 400;
    now = t0 + PING_AFTER_MS + 1000;
    await keepWarm(deps());
    expect(heldWarmRequests()).toEqual([]);
    expect(logs[0]).toMatch(/answered 400/);
  });

  it('lets go when its hour ran out unseen (the Mac slept)', async () => {
    now = t0 + 70 * 60_000;
    expect(await keepWarm(deps())).toBe(0);
    expect(heldWarmRequests()).toEqual([]);
  });
});

describe('the chat route', () => {
  const route = fs.readFileSync(path.join(__dirname, '..', 'app', 'api', 'chat', 'route.ts'), 'utf8');
  it('one cache lifetime for every turn in her own chats (notes and wake-ups too)', () => {
    expect(route).toMatch(/const ownChat = !isGroupTurn && !isDelegation;\s+llmSettings\.promptCacheTtl = ownChat \? '1h' : '5m';/);
    expect(route).not.toMatch(/promptCacheTtl = \(userInitiated/);
  });
  it('keeps warm after his messages and house notes, not after wake-ups', () => {
    expect(route).toMatch(/llmSettings\.cacheKeepAlive = ownChat && !freshContext && !isHeartbeat/);
  });
});

describe('modelChanges (the log line of a Choom save)', () => {
  it('names each model that changes, and warns when her model is left blank', () => {
    const before = { llmModel: 'claude-opus-5-5', llmProviderId: 'anthropic_1', wakeModel: 'deepseek/x' };
    expect(modelChanges(before, { llmModel: null, llmProviderId: 'anthropic_1', wakeModel: 'deepseek/x', name: 'Genesis' }))
      .toEqual(["model claude-opus-5-5 → (blank) ⚠️ (runs on the provider's first model)"]);
    expect(modelChanges(before, { llmModel: 'claude-sonnet-5-6' })).toEqual(['model claude-opus-5-5 → claude-sonnet-5-6']);
    expect(modelChanges(before, { name: 'Genesis' })).toEqual([]);
  });
});
