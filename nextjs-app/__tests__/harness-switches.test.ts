/**
 * Help for the model: per-model switches (2026-12-18, lib/harness-switches.ts).
 */
import { resolveHarnessSwitches, describeHarnessSwitches, HARNESS_SWITCH_KEYS } from '@/lib/harness-switches';
import { fullToolDefinition, slimToolDefinition, LLMClient } from '@/lib/llm-client';
import { defaultLLMSettings } from '@/lib/chat-defaults';
import type { ToolDefinition } from '@/lib/types';

describe('resolveHarnessSwitches', () => {
  test('a local model with no profile keeps every help, trimming as the global setting says', () => {
    expect(resolveHarnessSwitches(null, { local: true, globalCompress: true })).toEqual({
      forceToolOnIntent: true, shortToolDescriptions: true, compressToolOutputs: true, planFirst: true, pushOnGiveUp: true,
    });
    expect(resolveHarnessSwitches(null, { local: true, globalCompress: false }).compressToolOutputs).toBe(false);
  });

  test('a cloud model with no profile gets none of them, whatever the global trimming setting', () => {
    const s = resolveHarnessSwitches(null, { local: false, globalCompress: true });
    for (const k of HARNESS_SWITCH_KEYS) expect(s[k]).toBe(false);
    expect(describeHarnessSwitches(s)).toBe('none');
  });

  test("the profile's own choice wins either way", () => {
    const cloud = resolveHarnessSwitches({ modelId: 'x', planFirst: true, compressToolOutputs: true }, { local: false });
    expect(cloud.planFirst).toBe(true);
    expect(cloud.compressToolOutputs).toBe(true);
    expect(cloud.forceToolOnIntent).toBe(false);
    const local = resolveHarnessSwitches({ modelId: 'y', forceToolOnIntent: false, pushOnGiveUp: false }, { local: true, globalCompress: true });
    expect(local.forceToolOnIntent).toBe(false);
    expect(local.pushOnGiveUp).toBe(false);
    expect(local.shortToolDescriptions).toBe(true);
    expect(describeHarnessSwitches(local)).toBe('short tool descriptions, trim old tool results, plan first for multi-step asks');
  });
});

describe('tool descriptions: short or whole', () => {
  const long = 'Turns a light on. ' + 'It also explains, at length, how to pick the right entity and when not to. '.repeat(8);
  const tool: ToolDefinition = {
    name: 'demo_tool',
    description: long,
    parameters: {
      type: 'object',
      properties: {
        entity_id: { type: 'string', description: 'The entity.' },
        note: { type: 'string', description: 'An optional note with a long explanation of how to write it well.' },
      },
      required: ['entity_id'],
    },
  };

  test('the whole definition keeps every word', () => {
    const full = fullToolDefinition(tool) as { description: string; parameters: { properties: Record<string, { description?: string }> } };
    expect(full.description).toBe(long);
    expect(full.parameters.properties.note.description).toContain('long explanation');
  });

  test('the slim one is cut, as before', () => {
    const slim = slimToolDefinition(tool) as { description: string; parameters: { properties: Record<string, { description?: string }> } };
    expect(slim.description.length).toBeLessThanOrEqual(200);
    expect(slim.parameters.properties.note.description).toBeUndefined();
  });

  test('a client is short unless its settings say otherwise', () => {
    expect(new LLMClient({ ...defaultLLMSettings }).shortToolDescriptions).toBe(true);
    expect(new LLMClient({ ...defaultLLMSettings, shortToolDescriptions: false }).shortToolDescriptions).toBe(false);
  });
});
