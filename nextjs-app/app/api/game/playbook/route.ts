/**
 * GET /api/game/playbook?choom=<name>: what she keeps for herself about a game she plays with Donny and
 * the others, handed to the game before a battle.
 *
 * Ember Vigil seats the Chooms as its crew. Each of them may keep a playbook for it: a file of her own
 * in her own folder, selfies_<name>/ember_vigil_playbook.md (or games/ember_vigil_playbook.md if she
 * files it there: her folder is hers to arrange, and the one she wrote last wins). She writes it at
 * home, with her own tools and her own memory, when she likes; the note the game leaves after a battle
 * tells her that she may. The game asks for it before a battle, cleans it like any text from outside,
 * keeps it for that battle only and gives it back to her there, beside what she has learned in the game.
 *
 * It only reads. No turn is started, no model is called, nothing is spoken, the hologram isn't told,
 * and nothing is written, moved or created. She keeps none: the answer is an empty text. Ignored
 * from away.
 *
 * Only the first MAX_TEXT characters go out, and whatever is past them is lost to the battle. The
 * answer says so (`cut`) and gives the real length, so that the game can tell her in its next note:
 * a limit she is only told about once gets overrun (her board did, more than half the time, until
 * she put the check in its first line). The note that tells her she may keep a playbook says the
 * limit too, and advises the same first line.
 */
import * as fs from 'fs';
import * as path from 'path';
import { NextResponse } from 'next/server';
import prisma from '@/lib/db';
import { WORKSPACE_ROOT } from '@/lib/config';
import { PLAYBOOK_MAX, PLAYBOOK_SPOTS, ownFolder } from '@/lib/game-letter';
import { requestFromAway } from '@/lib/hologram-bus';

export const dynamic = 'force-dynamic';

/** The spots inside her own folder and the limit are the ones the letter in her inbox tells her (lib/game-letter.ts). */
const MAX_TEXT = PLAYBOOK_MAX;
/** A file far beyond a page is not a playbook: it isn't read at all. */
const MAX_FILE_BYTES = 200_000;

export async function GET(request: Request) {
  if (requestFromAway(request)) return NextResponse.json({ ok: false, away: true }, { status: 403 });
  const asked = new URL(request.url).searchParams.get('choom') ?? '';
  const name = asked.trim().toLowerCase();
  if (!name) return NextResponse.json({ ok: false, error: 'choom is required' }, { status: 400 });

  const choom = (await prisma.choom.findMany()).find((c) => c.name.toLowerCase() === name);
  if (!choom) return NextResponse.json({ ok: false, error: `no Choom named ${asked.slice(0, 40)}` }, { status: 404 });

  // The folder comes from her name as the database has it, never from the request.
  const folder = path.join(WORKSPACE_ROOT, ownFolder(choom.name));
  let best: { text: string; mtime: number; spot: string } | null = null;
  for (const spot of PLAYBOOK_SPOTS) {
    try {
      const file = path.join(folder, spot);
      const st = fs.statSync(file);
      if (!st.isFile() || st.size === 0 || st.size > MAX_FILE_BYTES) continue;
      if (best && st.mtimeMs <= best.mtime) continue;
      const text = fs.readFileSync(file, 'utf-8').trim();
      if (text) best = { text, mtime: st.mtimeMs, spot };
    } catch { /* not there */ }
  }
  if (!best) return NextResponse.json({ ok: true, choom: choom.name, text: '' });
  return NextResponse.json({
    ok: true, choom: choom.name, text: best.text.slice(0, MAX_TEXT), cut: best.text.length > MAX_TEXT,
    length: best.text.length, limit: MAX_TEXT, file: best.spot, updatedAt: new Date(best.mtime).toISOString(),
  });
}
