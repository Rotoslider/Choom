/**
 * The letter a game leaves in a Choom's inbox after a battle, beside the hidden note in her chat
 * (app/api/game/note): `choom_commons/for_<her>/ember_vigil_battles.md`.
 *
 * The note in her chat waits for Donny: she is only handed it at her next turn there. A Choom who
 * wakes herself up between two battles never saw it, so she could not think a battle over, or write
 * down what she wants to bring to the next one, until he had talked to her. Her inbox is what she
 * checks when she wakes (lib/commons.ts), so the same battle is left there as a letter.
 *
 * One letter, rewritten every time, never one a battle: an inbox that grows costs her tokens on
 * every check (Aloy's had 257 files in October). It holds her last BATTLES_KEPT battles, newest
 * first, and a letter that was rewritten counts as new to her again. What matters most stands
 * first, the head and the newest battle, since check_inbox hands her the first 4,000 characters of
 * a letter.
 *
 * The head says where her playbook for the game goes and how much of it is read (the same spots
 * and limit app/api/game/playbook reads by, which is why they live here): every time, because a
 * limit she is told once gets overrun.
 */
import * as fs from 'fs';
import * as path from 'path';
import { WORKSPACE_ROOT } from '@/lib/config';
import { inboxPath } from '@/lib/commons';

/** Where her playbook for the game may be, inside her own folder, in workspace (forward-slash) form. The letter names the first. */
export const PLAYBOOK_SPOTS = ['ember_vigil_playbook.md', 'games/ember_vigil_playbook.md'];
/** How much of a playbook is read; whatever is past it is lost to the battle. */
export const PLAYBOOK_MAX = 4000;
/** Her own folder in the workspace, from her name as the database has it. */
export const ownFolder = (name: string): string => `selfies_${name.toLowerCase()}`;

export const GAME_LETTER_FILE = 'ember_vigil_battles.md';
export const BATTLES_KEPT = 3;
/** Between the head and a battle, and between two battles. A battle has no empty line in it, so this is never inside one. */
const BETWEEN = '\n\n---\n\n';
/** A file of that name far beyond a letter is not one of ours: it is not read for earlier battles. */
const MAX_LETTER_BYTES = 100_000;

const oneBattle = (text: string): string => text.replace(/\r/g, '').replace(/\n{2,}/g, '\n').trim();

/** The battles in a letter as it stands, newest first. */
export function battlesInLetter(letter: string): string[] {
  return letter.split(BETWEEN).slice(1).map(oneBattle).filter(Boolean);
}

export function gameLetterText(name: string, battles: string[], when: Date = new Date()): string {
  const head = [
    '# Ember Vigil: your last battles',
    'From: the game Ember Vigil (not Donny, and not a sister)',
    `To: ${name}`,
    `Date: ${when.toLocaleString('en-US', { year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}`,
    '',
    'The game leaves this after every battle you sat in and rewrites it each time. It holds your last battles, three at most, newest first. Nothing has to be answered.',
    '',
    `If you want to bring something of your own to the next battle, keep a playbook for this game, in your own words: \`${ownFolder(name)}/${PLAYBOOK_SPOTS[0]}\`. `
      + `The game reads it before every battle and gives it back to you there. Only the first ${PLAYBOOK_MAX.toLocaleString('en-US')} characters are read and the rest is lost, `
      + 'so check the length before you save it, and shorten it first if it is over.',
  ].join('\n');
  return `${[head, ...battles].join(BETWEEN)}\n`;
}

export interface GameLetterLeft {
  /** Workspace-relative path of the letter. */
  path: string;
  letter: string;
  /** How many battles it holds now. */
  battles: number;
}

/**
 * Put a battle at the top of her letter, or only say what the letter would be (`dryRun`: nothing is
 * written). A battle that is sent twice stands once.
 */
export function leaveGameLetter(name: string, battle: string, opts: { root?: string; when?: Date; dryRun?: boolean } = {}): GameLetterLeft {
  const rel = `${inboxPath(name)}/${GAME_LETTER_FILE}`;
  const file = path.join(opts.root ?? WORKSPACE_ROOT, rel);
  const text = oneBattle(battle);
  let earlier: string[] = [];
  try {
    if (fs.statSync(file).size <= MAX_LETTER_BYTES) earlier = battlesInLetter(fs.readFileSync(file, 'utf-8'));
  } catch { /* no letter yet */ }
  const battles = [text, ...earlier.filter((b) => b !== text)].filter(Boolean).slice(0, BATTLES_KEPT);
  const letter = gameLetterText(name, battles, opts.when);
  if (!opts.dryRun) {
    const dir = path.dirname(file);
    fs.mkdirSync(dir, { recursive: true });
    // Whole or not at all: she may be reading her inbox at this moment. A name that starts with a dot is not listed there.
    const tmp = path.join(dir, `.${GAME_LETTER_FILE}.tmp`);
    fs.writeFileSync(tmp, letter, 'utf-8');
    fs.renameSync(tmp, file);
  }
  return { path: rel, letter, battles: battles.length };
}
