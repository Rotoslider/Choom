/**
 * POST /api/game/note { choom, text }: a note from a game that Donny played with the Chooms. Ember Vigil
 * leaves one for each of them after a battle (the seat she held, how it ended, what she said), so that
 * she knows of it when he talks to her about it afterwards.
 *
 * The note goes into her current 1:1 chat, picked the way the tower's talk route picks it (the most
 * recently updated chat that isn't an autonomous, delegation, briefing or group-scratch thread), as a
 * system message: the chat window doesn't show it and it never counts as his words; the chat route
 * hands it to her as a bracketed note where a line of his would stand.
 *
 * It only saves. No turn is started, no model is called, nothing is spoken, the hologram isn't told and
 * the chat isn't moved (updatedAt and lastUserMessageAt stay as they are). A note that follows another
 * game note she hasn't answered yet is added to that one, and the last three battles are kept: an
 * evening of battles leaves one note in the chat, not a dozen. She has no chat with him yet: nothing is
 * saved. Ignored from away. { dryRun: true } only reports which chat it would use.
 *
 * The same battle is also left in her inbox as a letter (lib/game-letter.ts): the note here waits for
 * Donny, and a Choom who wakes herself up before he talks to her would know nothing of the battle.
 * One letter, rewritten each time with her last three battles; it is written whether or not she has
 * a chat with him, and a letter that could not be written never keeps the note from being saved.
 * A dry run writes neither and answers with the letter as it would be.
 */
import { NextResponse } from 'next/server';
import prisma from '@/lib/db';
import { leaveGameLetter } from '@/lib/game-letter';
import { requestFromAway } from '@/lib/hologram-bus';

export const dynamic = 'force-dynamic';

const NOT_HIS_CONVERSATION = /^(\[Delegation\]|\[Autonomous\]|Briefing )/;
const OPENING = '[Note from the game Ember Vigil, not from Donny: ';
const CLOSING = " Talk about it if he brings it up; otherwise leave it, and don't mention this note.]";
const MAX_TEXT = 1500;
const BATTLES_KEPT = 3;
const BETWEEN = '\n\n';

export async function POST(request: Request) {
  if (requestFromAway(request)) return NextResponse.json({ ok: false, away: true }, { status: 403 });
  const body = (await request.json().catch(() => ({}))) as { choom?: unknown; text?: unknown; dryRun?: unknown };
  const name = typeof body.choom === 'string' ? body.choom.trim().toLowerCase() : '';
  // Square brackets are how a note is told from his words: none of them inside one.
  const text = typeof body.text === 'string' ? body.text.replace(/[[\]]/g, '').replace(/\n{2,}/g, '\n').trim().slice(0, MAX_TEXT) : '';
  if (!name || !text) return NextResponse.json({ ok: false, error: 'choom and text are required' }, { status: 400 });

  const choom = (await prisma.choom.findMany()).find((c) => c.name.toLowerCase() === name);
  if (!choom) return NextResponse.json({ ok: false, error: `no Choom named ${String(body.choom)}` }, { status: 404 });

  const dry = body.dryRun === true;
  let inbox: string | null = null;
  let letter: string | undefined;
  try {
    const left = leaveGameLetter(choom.name, text, { dryRun: dry });
    inbox = left.path;
    if (dry) letter = left.letter;
  } catch (e) {
    console.warn(`[game note] the letter for ${choom.name}'s inbox was not written: ${e instanceof Error ? e.message : String(e)}`);
  }

  const chats = await prisma.chat.findMany({ where: { choomId: choom.id, archived: false }, orderBy: { updatedAt: 'desc' } });
  const chat = chats.find((c) => !c.title || !(c.title.includes('[group scratch]') || NOT_HIS_CONVERSATION.test(c.title)));
  if (!chat) return NextResponse.json({ ok: inbox !== null, skipped: 'no conversation with him yet', inbox, ...(dry ? { dryRun: true, letter } : {}) });
  if (dry) return NextResponse.json({ ok: true, dryRun: true, choom: choom.name, chatId: chat.id, chatTitle: chat.title, inbox, letter });

  const last = await prisma.message.findFirst({ where: { chatId: chat.id }, orderBy: [{ createdAt: 'desc' }, { id: 'desc' }] });
  if (last && last.role === 'system' && last.content.startsWith(OPENING) && last.content.endsWith(CLOSING)) {
    const earlier = last.content.slice(OPENING.length, -CLOSING.length).split(BETWEEN).slice(-(BATTLES_KEPT - 1));
    await prisma.message.update({ where: { id: last.id }, data: { content: `${OPENING}${[...earlier, text].join(BETWEEN)}${CLOSING}` } });
    return NextResponse.json({ ok: true, choom: choom.name, chatId: chat.id, added: true, inbox });
  }
  await prisma.message.create({ data: { chatId: chat.id, role: 'system', content: `${OPENING}${text}${CLOSING}` } });
  return NextResponse.json({ ok: true, choom: choom.name, chatId: chat.id, inbox });
}
