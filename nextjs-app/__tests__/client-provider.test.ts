/**
 * Dec 24 2026: Genesis's wake-ups (DeepSeek V4.1 Flash on OpenRouter) were sent
 * to Anthropic, her primary's provider, once the DeepSeek profile was applied;
 * Anthropic answered 404 and every wake-up ran on Opus. The earlier wake-up
 * tests only checked which model was chosen, not which server got it.
 */
import fs from 'fs';
import path from 'path';
import { providerForClient } from '@/lib/client-provider';
import type { LLMProviderConfig } from '@/lib/types';

const anthropic: LLMProviderConfig = { id: 'anthropic_1', name: 'Anthropic', type: 'anthropic', endpoint: 'https://api.anthropic.com', apiKey: 'a', models: [] };
const openrouter: LLMProviderConfig = { id: 'openrouter_1', name: 'OpenRouter', type: 'openai', endpoint: 'https://openrouter.ai/api/v1', apiKey: 'o', models: [] };
const lmstudio: LLMProviderConfig = { id: 'lmstudio_1', name: 'Mac LM Studio', type: 'openai', endpoint: 'http://localhost:1234/v1', models: [] };
const providers = [anthropic, openrouter, lmstudio];

describe('the client after a model profile is applied', () => {
  test('a wake-up or room model on another provider keeps its own provider', () => {
    // Genesis: primary Opus (anthropic_1); Layer 4 switched to openrouter_1.
    expect(providerForClient('openrouter_1', providers)).toBe(openrouter);
  });

  test("her primary model's provider when nothing switched it", () => {
    expect(providerForClient('anthropic_1', providers)).toBe(anthropic);
  });

  test('local or unknown: no provider (plain local client)', () => {
    expect(providerForClient('local', providers)).toBeNull();
    expect(providerForClient(undefined, providers)).toBeNull();
    expect(providerForClient('gone_1', providers)).toBeNull();
  });

  test('the chat route rebuilds the client from the provider the layers chose', () => {
    const src = fs.readFileSync(path.join(__dirname, '..', 'app', 'api', 'chat', 'route.ts'), 'utf-8');
    const step = src.slice(src.indexOf('Reconstruct llmClient with updated settings'));
    const block = step.slice(0, step.indexOf('Model profile applied'));
    expect(block).toContain('providerForClient(activeProviderId, providers)');
    expect(block).not.toMatch(/choom\.llmProviderId/);
  });
});
