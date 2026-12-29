/**
 * A Choom save, told in the log: which of her models it changes (app/api/chooms/[id]/route.ts).
 * On Dec 28 2026 a save left Genesis's model blank and nothing showed how, so she ran a
 * day on the provider's first model (claude-opus-5) instead of the Sonnet 5.6 Donny chose.
 */
const MODEL_FIELDS: Array<[string, string]> = [
  ['llmProviderId', 'provider'], ['llmModel', 'model'],
  ['llmFallbackProvider1', 'fallback 1 provider'], ['llmFallbackModel1', 'fallback 1'],
  ['llmFallbackProvider2', 'fallback 2 provider'], ['llmFallbackModel2', 'fallback 2'],
  ['groupChatProvider', 'room provider'], ['groupChatModel', 'room model'],
  ['wakeProvider', 'wake-up provider'], ['wakeModel', 'wake-up model'],
];

/** "model claude-opus-5-5 → (blank)" for each model field a save changes. */
export function modelChanges(before: Record<string, unknown>, body: Record<string, unknown>): string[] {
  const shown = (v: unknown) => (v === null || v === undefined || v === '' ? '(blank)' : String(v));
  const out: string[] = [];
  for (const [field, label] of MODEL_FIELDS) {
    if (body[field] === undefined) continue;
    if (shown(before[field]) !== shown(body[field])) {
      const warn = field === 'llmModel' && shown(body[field]) === '(blank)' ? ' ⚠️ (runs on the provider\'s first model)' : '';
      out.push(`${label} ${shown(before[field])} → ${shown(body[field])}${warn}`);
    }
  }
  return out;
}
