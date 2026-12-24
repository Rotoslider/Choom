/**
 * Where a Choom keeps her growth journal ("WHO I'M BECOMING" in her prompt).
 *
 * The app only ever read selfies_<name>/growth_journal.md. Genesis moved hers
 * into journal/ on Dec 16 "so it sits with the journals" (her README says so),
 * and from then on her prompt had no "Who I'm becoming" section at all (found
 * Dec 24 2026). Her folder is hers to arrange: the app follows her, and tells
 * her where the file really is. If both spots have one, the one she wrote
 * last wins.
 */
import * as fs from 'fs';
import * as path from 'path';

/** Spots inside her own folder, in workspace (forward-slash) form. */
export const GROWTH_JOURNAL_SPOTS = ['growth_journal.md', 'journal/growth_journal.md'];

/** Workspace-relative path of her growth journal: the newest non-empty one, else the usual spot. */
export function growthJournalPath(root: string, choomName: string): string {
  const folder = `selfies_${choomName.toLowerCase()}`;
  let best: { rel: string; mtime: number } | null = null;
  for (const spot of GROWTH_JOURNAL_SPOTS) {
    const rel = `${folder}/${spot}`;
    try {
      const st = fs.statSync(path.join(root, rel));
      if (st.isFile() && st.size > 0 && (!best || st.mtimeMs > best.mtime)) best = { rel, mtime: st.mtimeMs };
    } catch { /* not there */ }
  }
  return best?.rel ?? `${folder}/growth_journal.md`;
}
