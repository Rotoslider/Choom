/**
 * Which provider a chat request's client talks to after its model profile is
 * applied (app/api/chat/route.ts, "Reconstruct llmClient with updated settings").
 *
 * Every layer that picks a provider (global, the Choom's own, a task override
 * such as her wake-up or group-room model, a project) records the one it chose
 * in activeProviderId. The profile step used to look the provider up again as
 * Choom → project → global, which skips a task override. On Dec 23 2026 Genesis
 * (primary Opus on Anthropic, wake-up model DeepSeek V4.1 Flash on OpenRouter)
 * had every wake-up sent to Anthropic with the DeepSeek name; Anthropic answered
 * 404 and the turn fell back to Opus. It only showed once DeepSeek V4.1 had a
 * profile (Dec 16) and her primary was on a different provider (Dec 23).
 */
import type { LLMProviderConfig } from '@/lib/types';

export function providerForClient(
  activeProviderId: string | null | undefined,
  providers: LLMProviderConfig[],
): LLMProviderConfig | null {
  if (!activeProviderId || activeProviderId === 'local') return null;
  return providers.find((p) => p.id === activeProviderId) ?? null;
}
