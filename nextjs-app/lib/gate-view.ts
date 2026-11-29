/**
 * The gate camera's picture, as Donny describes it (2026-11-29).
 *
 * The local vision model often gets the main gate's open/closed state wrong
 * on this view, and the Chooms spent many rounds re-checking it "even when I
 * say don't". Three gates are in the shot, and an open main gate is seen
 * end-on. The vision model now gets the layout with any question about a gate
 * camera picture, and the Chooms get Donny's note with every gate snapshot
 * (HOUSE_NOTES in skills/core/home-assistant/handler.ts).
 */

/** The gate camera's entities: camera.outside_gate_clear, _fluent, _snapshots_clear… */
export const GATE_CAMERA = /\bcamera\.outside_gate_/;

/** Given to the vision model ahead of a question about a gate camera picture. */
export const GATE_LAYOUT_FOR_VISION =
  'Layout of this gate camera picture, from the owner: there are three gates. ' +
  'On the far left, a chain-link gate in the fence line belongs to the neighbouring public land (BLM), not the owner: ignore it. ' +
  'Next, a 4-foot green panel walk gate on the left side of the driveway, hinged on its left. ' +
  'On the right, a 16-foot green panel main gate across the driveway, hinged on the right. ' +
  'Both green gates chain to two black 4-inch pipe posts that stand between them. ' +
  'When the main gate is CLOSED, its green bars span the driveway from the black pipes to the right post. ' +
  'When it is OPEN, it has swung in line with the camera\'s view: only its end shows on the right, seen along its length toward the big pivot post, ' +
  'and the driveway between the black pipes and the right post is open dirt. ' +
  'If you cannot tell whether a gate is open or closed, say so plainly rather than guess.';

/** Donny's note, given to a Choom with every gate camera snapshot. */
export const GATE_HOUSE_NOTE =
  "From Donny: this view shows three gates. Far left, the chain-link gate in the fence is the BLM's, not ours; ignore it. " +
  'Then our 4-ft green panel walk gate, left of the driveway, hinged on its left. ' +
  'On the right, our 16-ft green panel main gate, hinged on the right. ' +
  'Both green gates chain to the two black 4-inch pipe posts between them. ' +
  "When the main gate is open it swings in line with the camera's view: you see only its end on the right, looking along its length to the big pivot post, " +
  'and the driveway between the black pipes and the right post is open dirt. ' +
  'The vision model often gets open or closed wrong on this view. ' +
  "Take one look, say what you see and how sure you are, and don't re-check, zoom or ask the vision model again unless Donny asks.";

// Gate pictures saved under a name of a Choom's own choosing
// ("eve_gate_attempt.jpg"), remembered so analyze_image knows them too.
const KEY = '__choomGatePictures';
const g = globalThis as unknown as Record<string, Set<string> | undefined>;
const remembered: Set<string> = (g[KEY] ??= new Set<string>());
const MAX_REMEMBERED = 500;

function norm(p: string): string {
  return p.trim().replace(/^\.?\/+/, '').toLowerCase();
}

export function rememberGatePicture(workspacePath: string): void {
  if (remembered.size >= MAX_REMEMBERED) remembered.clear();
  remembered.add(norm(workspacePath));
}

export function isGatePicture(imagePath: string | undefined | null): boolean {
  if (!imagePath) return false;
  return /outside_gate/i.test(imagePath) || remembered.has(norm(imagePath));
}

/** The vision prompt, with the gate layout ahead of it for a gate camera picture. */
export function withGateLayout(prompt: string | undefined, imagePath: string | undefined | null): string | undefined {
  if (!isGatePicture(imagePath)) return prompt;
  return `${GATE_LAYOUT_FOR_VISION}\n\n${prompt?.trim() || 'Describe what you see.'}`;
}
