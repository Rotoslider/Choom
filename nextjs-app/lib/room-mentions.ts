/**
 * Who Donny is talking to in a room message.
 *
 * Round 0 of a room run is only the Chooms he names ("@Name", "Name," or the
 * name anywhere); no name means everyone. On 2026-11-29 he wrote "Genesis, I
 * see the picture that you took… Why don't each of you try one more time to
 * grab a gate snapshot", and only Genesis answered. Words that speak to the
 * whole room ("each of you", "all of you", "everyone, …") now mean everyone,
 * even with a name in the message.
 */

/** Phrases that speak to the whole room wherever they stand. */
// Not "both of you" / "you two": those go with the two names he just said.
const WHOLE_ROOM = new RegExp([
  String.raw`\b(?:each|all|every)\s+(?:one\s+)?of\s+you\b`, // each of you, each one of you, every one of you, all of you
  String.raw`\ball\s+(?:three|four|five)\s+of\s+you\b`,
  String.raw`\byou\s+all\b(?!\s+(?:set|right)\b)`, // "thank you all", not "are you all set?"
  String.raw`\byou\s+(?:guys|girls|each)\b`,
  String.raw`\by'all\b`,
].join('|'), 'i');

/**
 * "everyone" / "everybody" only when said TO the room: at the start of a
 * sentence, after a greeting, or set off by a comma ("Morning, everyone",
 * "OK everyone, …", "Thanks everybody."). "Genesis, tell everyone about it"
 * stays Genesis's.
 */
const EVERYONE_ADDRESSED = new RegExp([
  String.raw`(?:^|[.!?]\s+)(?:everyone|everybody)\b`,
  String.raw`\b(?:hey|hi|hello|ok|okay|alright|morning|evening|night|thanks|thank\s+you|so|well)\s*,?\s+(?:everyone|everybody)\b`,
  String.raw`,\s*(?:everyone|everybody)\s*(?:[,.!?]|$)`,
].join('|'), 'i');

export function speaksToWholeRoom(message: string): boolean {
  return WHOLE_ROOM.test(message) || EVERYONE_ADDRESSED.test(message);
}

/**
 * The participants Donny addressed by name, or an empty set for "everyone".
 * Matches "@Name", "Name:" / "Name," and a whole-word name anywhere.
 */
export function detectMentions(message: string, participants: Array<{ choomId: string; name: string }>): Set<string> {
  const matched = new Set<string>();
  if (speaksToWholeRoom(message)) return matched;
  const lower = message.toLowerCase();
  for (const p of participants) {
    const n = p.name.toLowerCase();
    if (n.length < 2) continue;
    const wordRe = new RegExp(`(^|[^a-z0-9])@?${n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}([^a-z0-9]|$)`, 'i');
    if (wordRe.test(lower)) matched.add(p.choomId);
  }
  return matched;
}
