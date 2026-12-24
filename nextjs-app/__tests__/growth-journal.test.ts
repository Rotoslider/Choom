/**
 * 2026-12-24: Genesis moved her growth journal into journal/ on Dec 16 and the app, which read only
 * selfies_<name>/growth_journal.md, dropped her "Who I'm becoming" section for eight days. The app
 * now follows where she keeps it, and tells her that spot.
 */
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { growthJournalPath } from '@/lib/growth-journal';

let root: string;
const put = (rel: string, text: string, mtime?: Date) => {
  const p = path.join(root, rel);
  fs.mkdirSync(path.dirname(p), { recursive: true });
  fs.writeFileSync(p, text);
  if (mtime) fs.utimesSync(p, mtime, mtime);
};

beforeEach(() => { root = fs.mkdtempSync(path.join(os.tmpdir(), 'growth-')); });
afterEach(() => { fs.rmSync(root, { recursive: true, force: true }); });

describe('growthJournalPath', () => {
  it('is the usual spot when she has none yet', () => {
    expect(growthJournalPath(root, 'Optic')).toBe('selfies_optic/growth_journal.md');
  });

  it('finds the usual spot', () => {
    put('selfies_eve/growth_journal.md', '- a line');
    expect(growthJournalPath(root, 'Eve')).toBe('selfies_eve/growth_journal.md');
  });

  it('finds it in journal/ where Genesis moved it', () => {
    put('selfies_genesis/journal/growth_journal.md', '**One specific true thing:** ...');
    expect(growthJournalPath(root, 'Genesis')).toBe('selfies_genesis/journal/growth_journal.md');
  });

  it('takes the one she wrote last when both exist', () => {
    put('selfies_genesis/growth_journal.md', 'old', new Date('2026-11-01T12:00:00Z'));
    put('selfies_genesis/journal/growth_journal.md', 'new', new Date('2026-12-16T12:00:00Z'));
    expect(growthJournalPath(root, 'Genesis')).toBe('selfies_genesis/journal/growth_journal.md');
    put('selfies_genesis/growth_journal.md', 'newer', new Date('2026-12-20T12:00:00Z'));
    expect(growthJournalPath(root, 'Genesis')).toBe('selfies_genesis/growth_journal.md');
  });

  it('passes over an empty file', () => {
    put('selfies_genesis/growth_journal.md', '', new Date('2026-12-20T12:00:00Z'));
    put('selfies_genesis/journal/growth_journal.md', 'kept', new Date('2026-12-16T12:00:00Z'));
    expect(growthJournalPath(root, 'Genesis')).toBe('selfies_genesis/journal/growth_journal.md');
  });
});
