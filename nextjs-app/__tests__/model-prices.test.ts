/**
 * Prices and per-call cost (lib/model-prices.ts, 2026-12-24). The Anthropic table below is
 * the real "Model pricing" table from the pricing page as read on Dec 24 2026.
 */
import fs from 'fs';
import os from 'os';
import path from 'path';
import {
  parseAnthropicPricing, parseOpenRouterModels, anthropicIdFromName, findPrice, callCost, priceKind,
  diffPrices, refreshPricesIfStale, type PriceFile,
} from '@/lib/model-prices';

const TABLE = "| Model | Base input tokens | 5m cache writes | 1h cache writes | Cache hits and refreshes | Output tokens |\n| :---- | :---- | :---- | :---- | :---- | :---- |\n| Claude Fable 5.2 | $8 / MTok | $10 / MTok | $16 / MTok | $0.20 / MTok<sup>1</sup> | $40 / MTok |\n| Claude Mythos 5.2 ([limited availability](https://support.claude.com/articles/14604842)) | $8 / MTok | $10 / MTok | $16 / MTok | $0.20 / MTok<sup>1</sup> | $40 / MTok |\n| Claude Fable 5.1 | $10 / MTok | $12.50 / MTok | $20 / MTok | $0.25 / MTok<sup>1</sup> | $50 / MTok |\n| Claude Mythos 5.1 ([limited availability](https://support.claude.com/articles/14604842)) | $10 / MTok | $12.50 / MTok | $20 / MTok | $0.25 / MTok<sup>1</sup> | $50 / MTok |\n| Claude Fable 5 | $10 / MTok | $12.50 / MTok | $20 / MTok | $1 / MTok | $50 / MTok |\n| Claude Mythos 5 ([limited availability](https://support.claude.com/articles/14604842)) | $10 / MTok | $12.50 / MTok | $20 / MTok | $1 / MTok | $50 / MTok |\n| Claude Opus 5.6 | $4 / MTok | $5 / MTok | $8 / MTok | $0.20 / MTok<sup>2</sup> | $20 / MTok |\n| Claude Opus 5.5 | $4 / MTok | $5 / MTok | $8 / MTok | $0.20 / MTok<sup>2</sup> | $20 / MTok |\n| Claude Opus 5 | $5 / MTok | $6.25 / MTok | $10 / MTok | $0.50 / MTok | $25 / MTok |\n| Claude Opus 4.8 | $5 / MTok | $6.25 / MTok | $10 / MTok | $0.50 / MTok | $25 / MTok |\n| Claude Opus 4.7 | $5 / MTok | $6.25 / MTok | $10 / MTok | $0.50 / MTok | $25 / MTok |\n| Claude Opus 4.6 | $5 / MTok | $6.25 / MTok | $10 / MTok | $0.50 / MTok | $25 / MTok |\n| Claude Opus 4.5 | $5 / MTok | $6.25 / MTok | $10 / MTok | $0.50 / MTok | $25 / MTok |\n| Claude Opus 4.1 ([retired, except on Claude Models on Google Cloud (Google managed) and Bedrock](https://platform.claude.com/docs/en/about-claude/model-deprecations)) | $15 / MTok | $18.75 / MTok | $30 / MTok | $1.50 / MTok | $75 / MTok |\n| Claude Opus 4 ([retired, except on Claude Models on Google Cloud (Google managed)](https://platform.claude.com/docs/en/about-claude/model-deprecations)) | $15 / MTok | $18.75 / MTok | $30 / MTok | $1.50 / MTok | $75 / MTok |\n| Claude Sonnet 5.6 | $2 / MTok | $2.50 / MTok | $4 / MTok | $0.10 / MTok<sup>2</sup> | $10 / MTok |\n| Claude Sonnet 5.5 | $2 / MTok | $2.50 / MTok | $4 / MTok | $0.10 / MTok<sup>2</sup> | $10 / MTok |\n| Claude Sonnet 5 | $2 / MTok<sup>3</sup> | $2.50 / MTok | $4 / MTok | $0.20 / MTok | $10 / MTok<sup>3</sup> |\n| Claude Sonnet 4.6 | $3 / MTok | $3.75 / MTok | $6 / MTok | $0.30 / MTok | $15 / MTok |\n| Claude Sonnet 4.5 ([retired, except on Amazon Bedrock (bedrock-runtime)](https://platform.claude.com/docs/en/about-claude/model-deprecations)) | $3 / MTok | $3.75 / MTok | $6 / MTok | $0.30 / MTok | $15 / MTok |\n| Claude Sonnet 4 ([retired, except on Claude Models on Google Cloud (Google managed)](https://platform.claude.com/docs/en/about-claude/model-deprecations)) | $3 / MTok | $3.75 / MTok | $6 / MTok | $0.30 / MTok | $15 / MTok |\n| Claude Haiku 5.5 (for prompts up to 100,000 tokens) | $0.10 / MTok | $0.125 / MTok | $0.20 / MTok | $0.01 / MTok | $0.50 / MTok |\n| Claude Haiku 5.5 (for prompts over 100,000 tokens) | $0.50 / MTok | $0.625 / MTok | $1 / MTok | $0.05 / MTok | $2.50 / MTok |\n| Claude Haiku 4.5 | $1 / MTok | $1.25 / MTok | $2 / MTok | $0.10 / MTok | $5 / MTok |";
const PAGE = `## Model pricing\n\nThe following table shows pricing for all Claude models:\n\n${TABLE}\n\n*<sup>1 footnote</sup>*\n`;

const emptyFile = (): PriceFile => ({
  anthropic: { checkedAt: null, ok: false, count: 0, models: {} },
  openrouter: { checkedAt: null, ok: false, count: 0, models: {} },
  changes: [],
});

describe('reading the Anthropic pricing page', () => {
  const prices = parseAnthropicPricing(PAGE);

  test('Opus 5.5: input, both cache writes, cache hits, output', () => {
    expect(prices['claude-opus-5-5']).toEqual({ input: 4, cacheWrite5m: 5, cacheWrite1h: 8, cacheRead: 0.2, output: 20 });
    expect(prices['claude-sonnet-5-5']).toEqual({ input: 2, cacheWrite5m: 2.5, cacheWrite1h: 4, cacheRead: 0.1, output: 10 });
  });

  test('names with notes and footnotes', () => {
    expect(anthropicIdFromName('Claude Opus 4.1 ([retired, except on Bedrock](https://x))')).toBe('claude-opus-4-1');
    expect(prices['claude-sonnet-5']).toMatchObject({ input: 2, output: 10 });
    expect(prices['claude-mythos-5-2']).toMatchObject({ input: 8, output: 40 });
  });

  test('Haiku 5.5 has a higher price past 100,000 prompt tokens', () => {
    expect(prices['claude-haiku-5-5']).toMatchObject({ input: 0.1, output: 0.5, over: { promptTokens: 100000, price: { input: 0.5, output: 2.5 } } });
  });

  test('a page whose table changed shape is refused, not half read', () => {
    expect(() => parseAnthropicPricing('## Model pricing\n\n| Model | Price |\n| :-- | :-- |\n| Claude Opus 5.5 | $4 |')).toThrow(/not found/);
  });
});

describe('reading OpenRouter\'s model list', () => {
  const many = Array.from({ length: 25 }, (_, i) => ({ id: `x/m${i}`, pricing: { prompt: '0.000001', completion: '0.000002' } }));
  const prices = parseOpenRouterModels({ data: [
    ...many,
    { id: 'deepseek/deepseek-v4.1-flash-1214', pricing: { prompt: '0.00000002', completion: '0.0000001', input_cache_read: '0.000000018' } },
    { id: 'anthropic/claude-opus-5.5', pricing: { prompt: '0.000004', completion: '0.00002', input_cache_read: '0.0000002', input_cache_write: '0.000005', input_cache_write_1h: '0.000008' } },
    { id: 'openrouter/auto', pricing: { prompt: '-1', completion: '-1' } },
  ] });

  test('USD per token becomes USD per million tokens', () => {
    expect(prices['deepseek/deepseek-v4.1-flash-1214']).toEqual({ input: 0.02, output: 0.1, cacheRead: 0.018 });
    expect(prices['anthropic/claude-opus-5.5']).toEqual({ input: 4, output: 20, cacheRead: 0.2, cacheWrite5m: 5, cacheWrite1h: 8 });
    expect(prices['openrouter/auto']).toBeUndefined();
  });
});

describe('which price list a call uses', () => {
  test('by endpoint', () => {
    expect(priceKind('https://api.anthropic.com', 'anthropic_1')).toBe('anthropic');
    expect(priceKind('https://openrouter.ai/api/v1', 'openrouter_1')).toBe('openrouter');
    expect(priceKind('http://localhost:1234/v1', 'lmstudio_1')).toBe('local');
    expect(priceKind('https://integrate.api.nvidia.com/v1', 'nvidia_1')).toBe('other');
  });

  test('Claude falls back to OpenRouter\'s copy, then to the built-in list', () => {
    const f = emptyFile();
    expect(findPrice('claude-opus-5-5', 'anthropic', f)?.from).toMatch(/built-in/);
    f.openrouter.models['anthropic/claude-opus-5.5'] = { input: 4, output: 20 };
    expect(findPrice('claude-opus-5-5', 'anthropic', f)?.from).toMatch(/OpenRouter/);
    f.anthropic.models['claude-opus-5-5'] = { input: 4, output: 20 };
    expect(findPrice('claude-opus-5-5', 'anthropic', f)?.from).toBe('Anthropic pricing page');
    expect(findPrice('some-model', 'other', f)).toBeNull();
  });
});

describe('what a call cost', () => {
  const f = emptyFile();

  test("Opus 5.5 message with the hour cache: Genesis's saved chat read, the new part written", () => {
    // 115k prompt: 112k read from cache, 2.5k written for an hour, 500 written for 5 minutes.
    const c = callCost({ promptTokens: 115_000, cachedTokens: 112_000, cacheWriteTokens: 3_000, cacheWrite1hTokens: 2_500, completionTokens: 600 }, { model: 'claude-opus-5-5', kind: 'anthropic' }, null, f);
    expect(c.source).toBe('prices');
    expect(c.parts!.cacheRead).toBeCloseTo(0.0224, 6);
    expect(c.parts!.cacheWrite).toBeCloseTo(0.02 + 0.0025, 6);
    expect(c.parts!.output).toBeCloseTo(0.012, 6);
    expect(c.usd).toBeCloseTo(0.0569, 4);
    expect(c.uncachedUsd).toBeCloseTo(0.472, 4);
  });

  test('the same message before: the whole prompt written again for 5 minutes', () => {
    const c = callCost({ promptTokens: 115_000, cachedTokens: 0, cacheWriteTokens: 115_000, cacheWrite1hTokens: 0, completionTokens: 600 }, { model: 'claude-opus-5-5', kind: 'anthropic' }, null, f);
    expect(c.usd).toBeCloseTo(0.587, 3);
  });

  test("OpenRouter's own figure wins; the split is scaled to it", () => {
    const c = callCost({ promptTokens: 60_000, cachedTokens: 50_000, cacheWriteTokens: 0, cacheWrite1hTokens: 0, completionTokens: 1_000 }, { model: 'deepseek/deepseek-v4.1-flash-1214', kind: 'openrouter' }, 0.0042, f);
    expect(c.source).toBe('provider');
    expect(c.usd).toBe(0.0042);
    const p = c.parts!;
    expect(p.input + p.cacheWrite + p.cacheRead + p.output).toBeCloseTo(0.0042, 10);
  });

  test('local models are free; an unknown cloud model has no price', () => {
    expect(callCost({ promptTokens: 9, cachedTokens: 0, cacheWriteTokens: 0, cacheWrite1hTokens: 0, completionTokens: 9 }, { model: 'qwen/qwen4-35b-a3b', kind: 'local' }, null, f)).toMatchObject({ usd: 0, source: 'free' });
    expect(callCost({ promptTokens: 9, cachedTokens: 0, cacheWriteTokens: 0, cacheWrite1hTokens: 0, completionTokens: 9 }, { model: 'mystery', kind: 'other' }, null, f)).toMatchObject({ usd: null, source: 'unknown' });
  });
});

describe('price changes and the daily check', () => {
  test('a changed price is logged; new and dropped models are not', () => {
    const changes = diffPrices('openrouter', { a: { input: 1, output: 2 }, gone: { input: 1, output: 1 } }, { a: { input: 1.5, output: 2 }, fresh: { input: 1, output: 1 } }, 'T');
    expect(changes).toEqual([{ at: 'T', source: 'openrouter', model: 'a', field: 'input', from: 1, to: 1.5 }]);
  });

  test('checked less than a day ago: no new check', () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'prices-'));
    const cwd = process.cwd();
    try {
      fs.mkdirSync(path.join(dir, 'data'));
      const f = emptyFile();
      f.anthropic.checkedAt = f.openrouter.checkedAt = new Date().toISOString();
      fs.writeFileSync(path.join(dir, 'data', 'model-prices.json'), JSON.stringify(f));
      process.chdir(dir);
      (globalThis as { __choomPrices?: unknown }).__choomPrices = undefined;
      expect(refreshPricesIfStale()).toBeNull();
    } finally {
      process.chdir(cwd);
      (globalThis as { __choomPrices?: unknown }).__choomPrices = undefined;
      fs.rmSync(dir, { recursive: true, force: true });
    }
  });
});
