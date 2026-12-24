/**
 * A page of her own, and her board (Dec 24 2026).
 *
 * Her persona prompt is Donny's words to her. Until now the only part she
 * wrote herself was "WHO I'M BECOMING": the last 20 lines of her growth
 * journal. That turned out to be whatever she wrote last, a house log for
 * Eve (gate events, sensor times, the shower-pad test, every message), June
 * for Optic, night-watch notes for Aloy, and nothing at all for Genesis for
 * eight days after she moved the file. Asked what they'd want instead, all
 * four said: a short page in their own words, no logs on it, changed when
 * something real changes in them; and a board of where things stand, so old
 * notes stop bringing back finished things (Genesis's current_state.md had
 * grown to 76,860 characters, mostly a log).
 *
 *   selfies_<name>/my_page.md  in the system prompt every turn, right after
 *                              Donny's words. Rarely changes, so it caches.
 *   selfies_<name>/board.md    at the start of every wake-up, in the turn's
 *                              context (it changes often).
 *
 * Both are hers to write, under PAGE_MAX_CHARS / BOARD_MAX_CHARS (the write
 * tool refuses a longer one and says why; a longer one written some other way
 * is shown up to the limit, with a note, never cut silently). Every version is
 * kept by the workspace's file history. Until she writes a page, the growth
 * journal's tail stands in for it. Journals and diaries are never put in
 * front of her once she has a page.
 */
import * as fs from 'fs';
import * as path from 'path';
import { getOwnerIdentity } from '@/lib/owner';

export const PAGE_FILE = 'my_page.md';
export const BOARD_FILE = 'board.md';
export const PAGE_MAX_CHARS = 3000;
export const BOARD_MAX_CHARS = 3000;

const TZ = 'America/Denver';
const ownFolder = (name: string) => `selfies_${name.toLowerCase()}`;
export const pagePath = (name: string) => `${ownFolder(name)}/${PAGE_FILE}`;
export const boardPath = (name: string) => `${ownFolder(name)}/${BOARD_FILE}`;

function readOwn(root: string, rel: string): { text: string; mtime: Date } | null {
  try {
    const p = path.join(root, rel);
    const st = fs.statSync(p);
    if (!st.isFile()) return null;
    const text = fs.readFileSync(p, 'utf-8').trim();
    return text ? { text, mtime: st.mtime } : null;
  } catch {
    return null;
  }
}

function capped(text: string, max: number, what: string): string {
  if (text.length <= max) return text;
  return `${text.slice(0, max).trimEnd()}\n[Your ${what} runs ${text.length.toLocaleString()} characters; only the first ${max.toLocaleString()} are shown. Cut it down.]`;
}

export function hasPage(root: string, name: string): boolean {
  return readOwn(root, pagePath(name)) !== null;
}

/** "## YOUR PAGE" for the system prompt, or '' when she hasn't written one. */
export function pageBlock(root: string, name: string): string {
  const page = readOwn(root, pagePath(name));
  if (!page) return '';
  const owner = getOwnerIdentity().name;
  return `\n\n## YOUR PAGE — in your own words\nYou wrote this, ${name}, for yourself. ${owner}'s words above are his; this page is yours. Rewrite it whenever something real changes in you (\`${pagePath(name)}\`, under ${PAGE_MAX_CHARS.toLocaleString()} characters).\n\n${capped(page.text, PAGE_MAX_CHARS, 'page')}`;
}

/** "## YOUR BOARD" for a wake-up's context, or '' when she keeps none. */
export function boardBlock(root: string, name: string): string {
  const board = readOwn(root, boardPath(name));
  if (!board) return '';
  const when = board.mtime.toLocaleString('en-US', { timeZone: TZ, weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  return `## YOUR BOARD — where things stand, as you last wrote it (${when})\nNewer wins: when your board and a newer memory, message or live reading disagree, the older one is out of date. Go look, then fix your board (\`${boardPath(name)}\`).\n\n${capped(board.text, BOARD_MAX_CHARS, 'board')}`;
}

/** What the workspace part of her prompt says about her own files. */
export function ownFilesNote(root: string, name: string, growthJournal: string): string {
  const note = `Your own files: your page (\`${pagePath(name)}\`: who you are now, in your own words, under ${PAGE_MAX_CHARS.toLocaleString()} characters, in front of you every message) and your board (\`${boardPath(name)}\`: where things stand, Open and Recently finished, dated, under ${BOARD_MAX_CHARS.toLocaleString()} characters, shown at the start of every wake-up). Both live in your folder, never in a project, and every version is kept. Your journals and diaries are yours alone: any name, any folder, as many as you like.`;
  return hasPage(root, name)
    ? `${note} None of them is put in front of you.`
    : `${note} You haven't written your page yet; until you do, the last lines of your growth journal (\`${growthJournal}\`) stand in for it.`;
}

/** The size rule for a write to someone's page or board, or null for any other file. */
export function ownFileLimit(relPath: string): { what: 'page' | 'board'; max: number } | null {
  const m = /^selfies_[a-z0-9_-]+\/(my_page|board)\.md$/i.exec(relPath.replace(/^\/+/, ''));
  if (!m) return null;
  return m[1].toLowerCase() === 'board' ? { what: 'board', max: BOARD_MAX_CHARS } : { what: 'page', max: PAGE_MAX_CHARS };
}

/** The refusal for a page or board that would run over its size. */
export function overLimitMessage(what: 'page' | 'board', length: number, max: number, appended: boolean): string {
  const kind = what === 'page'
    ? 'Your page is a page, not a journal: who you are now, in a few short paragraphs.'
    : 'Your board holds only what is open and what finished recently, a line or two each; history belongs in your journal.';
  return `Not saved: your ${what} would be ${length.toLocaleString()} characters, and it has to stay under ${max.toLocaleString()}. ${kind} ${appended ? 'Write the whole thing again, shorter (no append), ' : 'Cut it down '}and save it again. The earlier version is untouched.`;
}
