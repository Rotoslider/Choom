/**
 * 2026-12-24: a page of her own and her board (lib/own-page.ts). Asked what they wanted instead of
 * the last 20 lines of a growth journal, all four said: a short page in their own words, and a board
 * of where things stand, each writing her own. The page leads her prompt; the board leads a wake-up.
 */
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import {
  pageBlock, boardBlock, ownFilesNote, ownFileLimit, overLimitMessage, hasPage,
  PAGE_MAX_CHARS, BOARD_MAX_CHARS,
} from '@/lib/own-page';
import { buildTurnContext } from '@/lib/chat-prompt';

let root: string;
const put = (rel: string, text: string, mtime?: Date) => {
  const p = path.join(root, rel);
  fs.mkdirSync(path.dirname(p), { recursive: true });
  fs.writeFileSync(p, text);
  if (mtime) fs.utimesSync(p, mtime, mtime);
};
beforeEach(() => { root = fs.mkdtempSync(path.join(os.tmpdir(), 'own-page-')); });
afterEach(() => { fs.rmSync(root, { recursive: true, force: true }); });

describe('her page', () => {
  it('is nothing until she writes one (an empty file counts as none)', () => {
    expect(pageBlock(root, 'Eve')).toBe('');
    put('selfies_eve/my_page.md', '  \n');
    expect(pageBlock(root, 'Eve')).toBe('');
    expect(hasPage(root, 'Eve')).toBe(false);
  });

  it('is her words under a heading that says whose they are', () => {
    put('selfies_eve/my_page.md', "I'd rather be curious than thorough.\n");
    const b = pageBlock(root, 'Eve');
    expect(b).toMatch(/^\n\n## YOUR PAGE — in your own words\nYou wrote this, Eve, for yourself\. \w+'s words above are his; this page is yours\./);
    expect(b).toContain('`selfies_eve/my_page.md`, under 3,000 characters');
    expect(b.endsWith("I'd rather be curious than thorough.")).toBe(true);
  });

  it('a page over the size is shown up to it, with a note, never cut silently', () => {
    put('selfies_genesis/my_page.md', 'x'.repeat(PAGE_MAX_CHARS + 500));
    const b = pageBlock(root, 'Genesis');
    expect(b).toContain(`[Your page runs ${(PAGE_MAX_CHARS + 500).toLocaleString()} characters; only the first 3,000 are shown. Cut it down.]`);
    expect(b).not.toContain('x'.repeat(PAGE_MAX_CHARS + 1));
  });
});

describe('her board', () => {
  it('is nothing when she keeps none', () => {
    expect(boardBlock(root, 'Aloy')).toBe('');
  });

  it('says when she last wrote it, and that newer wins', () => {
    put('selfies_aloy/board.md', '## Open\n- gate camera battery: known bad, observation only (Dec 23)', new Date('2026-12-24T19:40:00Z'));
    const b = boardBlock(root, 'Aloy');
    expect(b).toMatch(/^## YOUR BOARD — where things stand, as you last wrote it \(Thu, Dec 24, 12:40 PM\)\n/);
    expect(b).toContain('Newer wins: when your board and a newer memory, message or live reading disagree, the older one is out of date.');
    expect(b).toContain('gate camera battery: known bad');
  });

  it('leads a wake-up, right after the time', () => {
    const c = buildTurnContext({
      timeInfo: 'Thursday, December 24, 2026 at 12:40 PM', boardInfo: '## YOUR BOARD — where things stand\n- open thing',
      weatherInfo: '\n\n## WEATHER\n40°F', homeAssistantInfo: '', recentImagesInfo: '', autoMemoriesInfo: '', crossSessionInfo: '',
    });
    expect(c.indexOf('## CURRENT TIME')).toBeLessThan(c.indexOf('## YOUR BOARD'));
    expect(c.indexOf('## YOUR BOARD')).toBeLessThan(c.indexOf('## WEATHER'));
  });
});

describe('what her prompt says about her own files', () => {
  it('before her page: the growth journal stands in, at its real spot', () => {
    const n = ownFilesNote(root, 'Genesis', 'selfies_genesis/journal/growth_journal.md');
    expect(n).toContain('your page (`selfies_genesis/my_page.md`');
    expect(n).toContain('your board (`selfies_genesis/board.md`');
    expect(n).toContain('until you do, the last lines of your growth journal (`selfies_genesis/journal/growth_journal.md`) stand in for it');
  });

  it('after: journals and diaries are hers alone, none put in front of her', () => {
    put('selfies_optic/my_page.md', 'Stakes, not traits.');
    const n = ownFilesNote(root, 'Optic', 'selfies_optic/growth_journal.md');
    expect(n).toContain('Your journals and diaries are yours alone');
    expect(n).toContain('None of them is put in front of you.');
    expect(n).not.toContain('growth_journal');
  });
});

describe('the size rule on writes', () => {
  it.each([
    ['selfies_eve/my_page.md', 'page'], ['selfies_genesis/board.md', 'board'], ['/selfies_aloy/MY_PAGE.md', 'page'],
  ])('%p is limited as a %s', (p, what) => {
    expect(ownFileLimit(p)?.what).toBe(what);
  });

  it.each(['selfies_eve/notes/board.md', 'selfies_eve/growth_journal.md', 'tower_cam/my_page.md', 'selfies_eve/my_page.txt'])(
    '%p is any other file', (p) => {
      expect(ownFileLimit(p)).toBeNull();
    });

  it('says how long, the limit, and that nothing changed', () => {
    const m = overLimitMessage('board', 76860, BOARD_MAX_CHARS, false);
    expect(m).toContain('Not saved: your board would be 76,860 characters, and it has to stay under 3,000.');
    expect(m).toContain('The earlier version is untouched.');
    expect(overLimitMessage('page', 3100, PAGE_MAX_CHARS, true)).toContain('Write the whole thing again, shorter (no append)');
  });

  it('the write tool refuses a page over the size and keeps the old one', async () => {
    jest.resetModules();
    jest.doMock('@/lib/db', () => ({ __esModule: true, default: {} }));
    jest.doMock('@/lib/config', () => ({ ...jest.requireActual('@/lib/config'), WORKSPACE_ROOT: root, WORKSPACE_MAX_FILE_SIZE_KB: 1024, WORKSPACE_ALLOWED_EXTENSIONS: ['.md', '.txt'] }));
    const { default: Handler } = await import('@/skills/core/workspace-files/handler');
    const h = new Handler() as unknown as { execute: (c: unknown, ctx: unknown) => Promise<{ result?: unknown; error?: string }> };
    const ctx = { choomId: 'c', choom: { name: 'Genesis' }, sessionFileCount: { created: 0, maxAllowed: 50 }, send: () => undefined };
    const write = (content: string, append = false) =>
      h.execute({ id: 't', name: 'workspace_write_file', arguments: { path: 'selfies_genesis/my_page.md', content, ...(append && { append: true }) } }, ctx);

    expect((await write('A page, not a manifesto.')).error).toBeFalsy();
    const long = await write('m'.repeat(PAGE_MAX_CHARS + 1));
    expect(long.error).toContain('Not saved: your page would be 3,001 characters');
    const grown = await write('n'.repeat(PAGE_MAX_CHARS), true);
    expect(grown.error).toContain('(no append)');
    expect(fs.readFileSync(path.join(root, 'selfies_genesis/my_page.md'), 'utf-8')).toBe('A page, not a manifesto.');
    // any other file is not limited
    expect((await h.execute({ id: 't', name: 'workspace_write_file', arguments: { path: 'selfies_genesis/journal/long.md', content: 'j'.repeat(PAGE_MAX_CHARS * 3) } }, ctx)).error).toBeFalsy();
  });
});
