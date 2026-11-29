/**
 * What a tool's failures count against within one turn.
 *
 * The agentic loop switches a tool off for the rest of a turn after it fails
 * twice. For most tools that is the tool itself. A camera snapshot, though,
 * fails because of ONE camera: on 2026-11-29 the sleeping gate camera gave
 * two 500s and Genesis could then not take the tower camera's picture either
 * ("the snapshot tool had already tripped its own failure counter"). Its
 * failures now count per camera, so only that camera is switched off.
 */

const PER_TARGET_TOOLS = new Set(['ha_get_camera_snapshot']);
const SEP = '|';

export function failureKey(toolName: string, args: Record<string, unknown> | undefined | null): string {
  if (!PER_TARGET_TOOLS.has(toolName)) return toolName;
  const target = String(args?.entity_id ?? args?.camera ?? '').trim().toLowerCase();
  return target ? `${toolName}${SEP}${target}` : toolName;
}

/** The tool name inside a failure key. */
export function toolOfFailureKey(key: string): string {
  const i = key.indexOf(SEP);
  return i < 0 ? key : key.slice(0, i);
}

/** The camera (or other target) inside a failure key, if it has one. */
export function targetOfFailureKey(key: string): string | null {
  const i = key.indexOf(SEP);
  return i < 0 ? null : key.slice(i + 1);
}
