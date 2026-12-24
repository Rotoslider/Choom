/** The usage page's cost report (lib/usage-costs.ts, 2026-12-24). */
import { rowCost, buildCostReport, localDay, type UsageRow } from '@/lib/usage-costs';
import type { PriceFile } from '@/lib/model-prices';

const file: PriceFile = {
  anthropic: { checkedAt: null, ok: false, count: 0, models: {} },
  openrouter: { checkedAt: null, ok: false, count: 0, models: {} },
  changes: [],
};

let n = 0;
function row(p: Partial<UsageRow>): UsageRow {
  return {
    id: `r${++n}`, choomId: 'g', choomName: 'Genesis', model: 'claude-opus-5-5', provider: 'anthropic_1',
    endpoint: 'https://api.anthropic.com', promptTokens: 0, completionTokens: 0, cachedPromptTokens: null,
    cacheWriteTokens: null, cacheWrite1hTokens: null, costUsd: null, costSource: null, iterations: 1,
    toolCalls: 0, durationMs: 1000, source: 'chat', timestamp: new Date('2026-12-23T18:00:00-07:00'), ...p,
  };
}

describe('one row', () => {
  test('an older Opus row: the uncached part was written to the cache at 1.25x (estimated)', () => {
    const c = rowCost(row({ promptTokens: 110_000, cachedPromptTokens: 0, completionTokens: 500 }), file);
    expect(c.estimated).toBe(true);
    expect(c.usd).toBeCloseTo(110_000 * 5 / 1e6 + 500 * 20 / 1e6, 6);
  });

  test('before automatic caching (Nov 4) it was plain input', () => {
    const c = rowCost(row({ promptTokens: 100_000, completionTokens: 0, timestamp: new Date('2026-10-30T12:00:00-07:00') }), file);
    expect(c.usd).toBeCloseTo(0.4, 6);
  });

  test('a recorded cost wins and the split adds up to it', () => {
    const c = rowCost(row({ promptTokens: 100_000, cachedPromptTokens: 90_000, cacheWriteTokens: 10_000, cacheWrite1hTokens: 10_000, completionTokens: 1000, costUsd: 0.12 }), file);
    expect(c.estimated).toBe(false);
    expect(c.usd).toBe(0.12);
    expect(c.parts!.input + c.parts!.cacheWrite + c.parts!.cacheRead + c.parts!.output).toBeCloseTo(0.12, 10);
  });

  test('a local model is free, not estimated', () => {
    expect(rowCost(row({ model: 'qwen/qwen4-35b-a3b', provider: 'lmstudio_1', endpoint: 'http://localhost:1234/v1', promptTokens: 9 }), file))
      .toMatchObject({ usd: 0, estimated: false, kind: 'local' });
  });
});

describe('the report', () => {
  const rows = [
    row({ promptTokens: 110_000, completionTokens: 500, costUsd: 0.6 }),
    row({ source: 'heartbeat', model: 'deepseek/deepseek-v4.1-flash-1214', provider: 'openrouter_1', endpoint: 'https://openrouter.ai/api/v1', promptTokens: 60_000, completionTokens: 900, costUsd: 0.004 }),
    row({ choomId: 'a', choomName: 'Aloy', source: 'heartbeat', model: 'qwen/qwen4-35b-a3b', provider: 'lmstudio_1', endpoint: 'http://localhost:1234/v1', promptTokens: 100_000 }),
  ];
  const r = buildCostReport(rows, { from: new Date('2026-12-23T00:00:00-07:00'), now: new Date('2026-12-24T00:00:00-07:00'), file });

  test('per Choom, per kind and per model', () => {
    expect(r.totals.usd).toBeCloseTo(0.604, 6);
    const g = r.chooms.find(c => c.name === 'Genesis')!;
    expect(g.byKind.chat.usd).toBeCloseTo(0.6, 6);
    expect(g.byKind.heartbeat.usd).toBeCloseTo(0.004, 6);
    expect(Object.keys(g.byModel).sort()).toEqual(['claude-opus-5-5', 'deepseek/deepseek-v4.1-flash-1214']);
    expect(r.chooms.find(c => c.name === 'Aloy')!.usd).toBe(0);
  });

  test("days follow the Mac's clock, and the models list shows where each price came from", () => {
    expect(r.daily.map(d => d.date)).toEqual([localDay(rows[0].timestamp)]);
    expect(r.models.find(m => m.model === 'claude-opus-5-5')!.from).toMatch(/built-in/);
    expect(r.recent).toHaveLength(3);
  });
});
