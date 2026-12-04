/**
 * Qwen4 in LM Studio sets thinking with reasoning_effort and ignores
 * chat_template_kwargs.enable_thinking (2026-12-04: with the flag false it
 * still spent 25 tokens thinking; reasoning_effort "none" spent 0). Its
 * profile names an effort, and the client sends "none" when thinking is off.
 * Models without an effort in their profile must not get the field at all.
 */
const mockFetch = jest.fn();
jest.mock('undici', () => ({ Agent: class {}, fetch: (...args: unknown[]) => mockFetch(...args) }));

import { LLMClient, reasoningEffortFor } from '../lib/llm-client';
import { findLLMProfile, findVisionProfile } from '../lib/model-profiles';
import type { LLMSettings } from '../lib/types';

const base: LLMSettings = {
  endpoint: 'http://localhost:1234/v1',
  model: 'qwen/qwen4-35b-a3b',
  temperature: 0.7,
  maxTokens: 100,
  contextLength: 131072,
  topP: 0.8,
  frequencyPenalty: 0,
  presencePenalty: 0,
};

async function bodySent(settings: LLMSettings): Promise<Record<string, unknown>> {
  mockFetch.mockReset();
  mockFetch.mockResolvedValue(
    new Response(JSON.stringify({ choices: [{ message: { content: 'ok' }, finish_reason: 'stop' }] }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }),
  );
  await new LLMClient(settings).chat([{ role: 'user', content: 'hi' }]);
  expect(mockFetch).toHaveBeenCalledTimes(1);
  return JSON.parse((mockFetch.mock.calls[0][1] as { body: string }).body);
}

describe('reasoning_effort', () => {
  test('the Qwen4 profile has thinking off and names an effort', () => {
    const p = findLLMProfile('qwen/qwen4-35b-a3b');
    expect(p).not.toBeNull();
    expect(p!.modelId).toBe('qwen/qwen4-35b-a3b');
    expect(p!.enableThinking).toBe(false);
    expect(p!.reasoningEffort).toBe('low');
  });

  test('the Qwen4 vision profile: low thinking, pictures up to 2048 on the long side', () => {
    const v = findVisionProfile('qwen/qwen4-35b-a3b');
    expect(v!.modelId).toBe('qwen/qwen4-35b-a3b');
    expect(v!.reasoningEffort).toBe('low');
    expect(v!.customImageSize).toBe(true);
    expect(v!.maxImageDimension).toBe(2048);
    expect(findVisionProfile('qwen/qwen3.8-27b')!.reasoningEffort).toBeUndefined();
  });

  test('Qwen 3.8 keeps its own profile and has no effort', () => {
    const p = findLLMProfile('qwen/qwen3.8-27b');
    expect(p!.modelId).toBe('qwen/qwen3.8-27b');
    expect(p!.reasoningEffort).toBeUndefined();
  });

  test('thinking off sends none, thinking on sends the profile effort', () => {
    expect(reasoningEffortFor({ reasoningEffort: 'low', enableThinking: false })).toBe('none');
    expect(reasoningEffortFor({ reasoningEffort: 'low', enableThinking: true })).toBe('low');
    expect(reasoningEffortFor({ reasoningEffort: 'high', enableThinking: undefined })).toBe('high');
  });

  test('no effort in the settings: the field is not sent', async () => {
    expect(reasoningEffortFor({ enableThinking: false })).toBeUndefined();
    const sent = await bodySent({ ...base, model: 'qwen/qwen3.8-27b', enableThinking: false });
    expect('reasoning_effort' in sent).toBe(false);
    expect(sent.chat_template_kwargs).toEqual({ enable_thinking: false });
  });

  test('the request carries reasoning_effort for Qwen4', async () => {
    const off = await bodySent({ ...base, enableThinking: false, reasoningEffort: 'low' });
    expect(off.reasoning_effort).toBe('none');
    const on = await bodySent({ ...base, enableThinking: true, reasoningEffort: 'low' });
    expect(on.reasoning_effort).toBe('low');
  });
});
