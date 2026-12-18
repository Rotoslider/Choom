/**
 * Help for the model — per-model switches (2026-12-18).
 *
 * Much of the agent loop was written in Feb–Apr 2026 for small local models
 * that described actions instead of calling tools, lost track of long chats
 * and gave up early. The girls now run Qwen4 (local), DeepSeek V4.1 Flash and
 * sometimes Opus 5.5, and on those the same helps cost more than they give:
 * forced first calls, tool docs cut short, a separate planning call, a push
 * back when she says honestly that she couldn't do something, and trimming
 * old tool results (which breaks the cloud's prompt cache).
 *
 * Each help is a switch on the model's profile (Settings → LLM → Model
 * profiles). Unset means: ON for a model on Donny's own machines (LM Studio),
 * OFF for a cloud model. Old tool-result trimming follows the global
 * "Compress tool outputs" setting for a local model. The review that led here
 * is in notes/choom-harness-review-2026-12-18.md on the NUC.
 */
import type { LLMModelProfile } from './types';

export interface HarnessSwitches {
  /** First round: force a tool call when the message clearly asks for one tool (reminder, calendar, music…). */
  forceToolOnIntent: boolean;
  /** Cut each tool's description to about 200 characters and drop optional parameter docs. */
  shortToolDescriptions: boolean;
  /** Trim old tool results before each new round. Saves room; breaks a prompt cache. */
  compressToolOutputs: boolean;
  /** For a multi-step ask, make a plan in a separate call before the turn starts. */
  planFirst: boolean;
  /** When she says she couldn't do something, ask once whether there is another way. */
  pushOnGiveUp: boolean;
}

export const HARNESS_SWITCH_KEYS: (keyof HarnessSwitches)[] = [
  'forceToolOnIntent', 'shortToolDescriptions', 'compressToolOutputs', 'planFirst', 'pushOnGiveUp',
];

/** Plain words for the settings page and the log. */
export const HARNESS_SWITCH_LABELS: Record<keyof HarnessSwitches, { label: string; help: string }> = {
  forceToolOnIntent: {
    label: 'Force a tool call on clear asks',
    help: 'On the first round, when a message plainly asks for one tool (a reminder, the calendar, music), make her call it.',
  },
  shortToolDescriptions: {
    label: 'Short tool descriptions',
    help: 'Cut each tool description to about 200 characters. Saves room for a small model; drops the "how to use it well" parts.',
  },
  compressToolOutputs: {
    label: 'Trim old tool results',
    help: 'Shorten tool results she has already used before each new round. Saves room; makes a cloud model re-read the whole chat at full price.',
  },
  planFirst: {
    label: 'Plan first for multi-step asks',
    help: 'Make a step-by-step plan in a separate call before starting. Each plan is one more call carrying the whole chat.',
  },
  pushOnGiveUp: {
    label: 'Ask again when she says she couldn\'t',
    help: 'When her reply says she was unable to do something, ask her once whether a different way would work.',
  },
};

/**
 * The switches for one turn. `profile` may be null (a model with no profile);
 * `local` is true for a model served from Donny's own machines.
 */
export function resolveHarnessSwitches(
  profile: Partial<LLMModelProfile> | null | undefined,
  opts: { local: boolean; globalCompress?: boolean },
): HarnessSwitches {
  const local = opts.local;
  const pick = (v: boolean | undefined, dflt: boolean) => (typeof v === 'boolean' ? v : dflt);
  return {
    forceToolOnIntent: pick(profile?.forceToolOnIntent, local),
    shortToolDescriptions: pick(profile?.shortToolDescriptions, local),
    compressToolOutputs: pick(profile?.compressToolOutputs, local && !!opts.globalCompress),
    planFirst: pick(profile?.planFirst, local),
    pushOnGiveUp: pick(profile?.pushOnGiveUp, local),
  };
}

/** One log line: "force on clear asks, short tool docs" or "none (full help off)". */
export function describeHarnessSwitches(s: HarnessSwitches): string {
  const on = HARNESS_SWITCH_KEYS.filter(k => s[k]).map(k => HARNESS_SWITCH_LABELS[k].label.toLowerCase());
  return on.length ? on.join(', ') : 'none';
}
