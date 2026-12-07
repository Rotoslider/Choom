/**
 * Prompt echo guard (2026-12-06).
 *
 * A cheap cloud model on a wake-up sometimes stops writing and copies out
 * what the app handed it: the "[Context for this turn …]" block (time,
 * weather, recent images, recalled memories), then the fixed rules and the
 * tool list. Genesis's 5:40 PM check-in saved 14,385 characters of it as her
 * reply and it went to Signal; Aloy's heartbeats did the same on Nov 29,
 * Nov 30 and Dec 1 (all DeepSeek Flash). The repetition guards only trimmed
 * the repeats inside it.
 *
 * A reply is an echo when it carries the context block's header, or when
 * several of its long lines are, word for word, lines of the system prompt
 * or of what the app put in the user's turn. Her own earlier replies and
 * tool results are not counted: quoting those is ordinary.
 */

/** A line shorter than this is too common to mean anything ("## Tools"). */
const MIN_LINE = 40;
/** This many copied long lines make a reply an echo. */
const ECHO_LINES = 3;

/** The start of buildTurnContext's block (lib/chat-prompt.ts), up to the owner's name. */
export const TURN_CONTEXT_HEADER = '[Context for this turn, from the app';

const squash = (line: string) => line.replace(/\s+/g, ' ').trim();

function textOf(content: unknown): string {
  if (typeof content === 'string') return content;
  if (Array.isArray(content)) {
    return content.map(part => (part && typeof part === 'object' && typeof (part as { text?: unknown }).text === 'string')
      ? (part as { text: string }).text : '').join('\n');
  }
  return '';
}

/** The long lines of everything the app wrote into this call: system and user messages. */
export function promptLines(messages: { role: string; content?: unknown }[]): Set<string> {
  const lines = new Set<string>();
  for (const m of messages) {
    if (m.role !== 'system' && m.role !== 'user') continue;
    for (const raw of textOf(m.content).split('\n')) {
      const line = squash(raw);
      if (line.length >= MIN_LINE) lines.add(line);
    }
  }
  return lines;
}

/** Is this reply the app's own prompt copied out? `copied` is how many long lines matched. */
export function promptEcho(reply: string, prompt: Set<string>): { echo: boolean; copied: number } {
  let copied = 0;
  const seen = new Set<string>();
  for (const raw of reply.split('\n')) {
    const line = squash(raw);
    if (line.length < MIN_LINE || seen.has(line)) continue;
    seen.add(line);
    if (prompt.has(line)) copied++;
  }
  return { echo: copied >= ECHO_LINES || reply.includes(TURN_CONTEXT_HEADER), copied };
}

/** What she is told, once, after an echoed reply was dropped. */
export const PROMPT_ECHO_NOTE = '[System] Your last output was not a reply: it copied out the app\'s own context and instructions, and it was dropped before anyone saw it. Write your actual message now, in your own words, as you normally would. Do not quote the context, the rules or the tool list.';
