/**
 * 2026-12-27: after a battle the game leaves a letter in a Choom's inbox as well as the hidden note
 * in her chat (lib/game-letter.ts, app/api/game/note), so that a Choom who wakes herself up reads of
 * the battle without Donny having talked to her first.
 */
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';

let root: string;
jest.mock('@/lib/config', () => ({ ...jest.requireActual('@/lib/config'), get WORKSPACE_ROOT() { return root; } }));

let chats: { id: string; title: string | null }[] = [];
let lastMessage: { id: string; role: string; content: string } | null = null;
const created: { chatId: string; role: string; content: string }[] = [];
jest.mock('@/lib/db', () => ({
  __esModule: true,
  prisma: {},
  default: {
    choom: { findMany: jest.fn(async () => [{ id: 'c1', name: 'Mara' }]) },
    chat: { findMany: jest.fn(async () => chats) },
    message: {
      findFirst: jest.fn(async () => lastMessage),
      create: jest.fn(async ({ data }: { data: { chatId: string; role: string; content: string } }) => { created.push(data); return data; }),
      update: jest.fn(async () => ({})),
    },
  },
}));
jest.mock('@/lib/hologram-bus', () => ({ __esModule: true, requestFromAway: () => false }));

import { readInbox } from '@/lib/commons';
import { BATTLES_KEPT, GAME_LETTER_FILE, PLAYBOOK_MAX, PLAYBOOK_SPOTS, battlesInLetter, leaveGameLetter } from '@/lib/game-letter';
import { POST } from '@/app/api/game/note/route';

const INBOX = 'choom_commons/for_mara';
const LETTER = `${INBOX}/${GAME_LETTER_FILE}`;
const file = (): string => path.join(root, LETTER);
const battle = (n: number, filler = 0): string =>
  `Ember Vigil, 27 December 2026. Field ${n}, a skirmish on warden. You held the lead's seat.\nThe Hearth held: 5 of 8 Embers kept.${filler ? `\n${'x'.repeat(filler)}` : ''}`;
/** As if written later than anything she has read: two writes in one millisecond would look read. */
const later = (seconds: number): void => { const t = new Date(Date.now() + seconds * 1000); fs.utimesSync(file(), t, t); };

beforeEach(() => {
  root = fs.mkdtempSync(path.join(os.tmpdir(), 'game-letter-'));
  chats = [{ id: 'chat1', title: 'Evening' }];
  lastMessage = null;
  created.length = 0;
});
afterEach(() => fs.rmSync(root, { recursive: true, force: true }));

describe('the letter a game leaves in her inbox', () => {
  it('is one letter that she reads as new when she checks her inbox, and not again', () => {
    const left = leaveGameLetter('Mara', battle(1));
    expect([left.path, left.battles]).toEqual([LETTER, 1]);
    const inbox = readInbox('Mara');
    expect(inbox.newCount).toBe(1);
    expect(inbox.items[0]).toMatchObject({ name: GAME_LETTER_FILE, kind: 'letter', seen: false });
    const text = inbox.items[0].text ?? '';
    expect(text).toContain('From: the game Ember Vigil (not Donny, and not a sister)');
    expect(text).toContain('To: Mara');
    expect(text).toContain(`\`selfies_mara/${PLAYBOOK_SPOTS[0]}\``);
    expect(text).toContain('Only the first 4,000 characters are read');
    expect(PLAYBOOK_MAX).toBe(4000);
    expect(text).toContain('Field 1, a skirmish');
    expect(readInbox('Mara').newCount).toBe(0);
  });

  it('keeps her last three battles in that one file, newest first, and is new to her again each time', () => {
    leaveGameLetter('Mara', battle(1));
    readInbox('Mara');
    for (const n of [2, 3, 4]) leaveGameLetter('Mara', battle(n));
    later(5);
    expect(BATTLES_KEPT).toBe(3);
    expect(battlesInLetter(fs.readFileSync(file(), 'utf-8'))).toEqual([battle(4), battle(3), battle(2)]);
    // One file whatever the number of battles, and nothing half-written left where the inbox lists it.
    expect(fs.readdirSync(path.join(root, INBOX)).filter((n) => n !== '.seen.json')).toEqual([GAME_LETTER_FILE]);
    const inbox = readInbox('Mara');
    expect([inbox.newCount, inbox.olderCount]).toEqual([1, 0]);
    expect(inbox.items[0].text).toContain('Field 4');
  });

  it('holds a battle once when it is sent twice', () => {
    leaveGameLetter('Mara', battle(1));
    leaveGameLetter('Mara', battle(2));
    expect(leaveGameLetter('Mara', battle(2)).battles).toBe(2);
    expect(battlesInLetter(fs.readFileSync(file(), 'utf-8'))).toEqual([battle(2), battle(1)]);
  });

  it('takes a battle with empty lines or a rule of dashes in it as one battle', () => {
    leaveGameLetter('Mara', 'One line.\n\n---\n\nAnother line.\r\n\r\nA third.');
    leaveGameLetter('Mara', battle(2));
    expect(battlesInLetter(fs.readFileSync(file(), 'utf-8'))).toEqual([battle(2), 'One line.\n---\nAnother line.\nA third.']);
  });

  it('only says what the letter would be on a dry run', () => {
    const left = leaveGameLetter('Mara', battle(1), { dryRun: true });
    expect(left.letter).toContain('Field 1');
    expect(fs.existsSync(file())).toBe(false);
    expect(fs.existsSync(path.join(root, INBOX))).toBe(false);
  });

  it('has the head and the whole newest battle inside what a check of the inbox hands her, however long the battles are', () => {
    for (const n of [1, 2, 3]) leaveGameLetter('Mara', battle(n, 1400));
    const text = readInbox('Mara').items[0].text ?? '';
    expect(fs.readFileSync(file(), 'utf-8').length).toBeGreaterThan(4000);
    expect(text).toContain('letter truncated');
    expect(text).toContain(`\`selfies_mara/${PLAYBOOK_SPOTS[0]}\``);
    expect(text).toContain(battle(3, 1400));
  });
});

describe('POST /api/game/note', () => {
  const post = async (body: unknown): Promise<Record<string, unknown>> =>
    (await POST(new Request('http://localhost:3000/api/game/note', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) }))).json();

  it('saves the note in her chat and leaves the letter in her inbox', async () => {
    expect(await post({ choom: 'mara', text: battle(1) })).toEqual({ ok: true, choom: 'Mara', chatId: 'chat1', inbox: LETTER });
    expect(created).toHaveLength(1);
    expect(created[0]).toMatchObject({ chatId: 'chat1', role: 'system' });
    expect(created[0].content).toContain('Field 1');
    expect(battlesInLetter(fs.readFileSync(file(), 'utf-8'))).toEqual([battle(1)]);
  });

  it('leaves the letter for a Choom who has no chat with him yet', async () => {
    chats = [];
    expect(await post({ choom: 'Mara', text: battle(1) })).toEqual({ ok: true, skipped: 'no conversation with him yet', inbox: LETTER });
    expect(created).toHaveLength(0);
    expect(fs.existsSync(file())).toBe(true);
  });

  it('writes neither on a dry run, and answers with the letter as it would be', async () => {
    const answer = await post({ choom: 'Mara', text: battle(1), dryRun: true });
    expect(answer).toMatchObject({ ok: true, dryRun: true, chatId: 'chat1', inbox: LETTER });
    expect(String(answer.letter)).toContain('Field 1');
    expect(created).toHaveLength(0);
    expect(fs.existsSync(file())).toBe(false);
  });

  it('still saves the note when the letter cannot be written', async () => {
    fs.writeFileSync(path.join(root, 'choom_commons'), 'a file where the folder should be');
    const warn = jest.spyOn(console, 'warn').mockImplementation(() => {});
    try {
      expect(await post({ choom: 'Mara', text: battle(1) })).toEqual({ ok: true, choom: 'Mara', chatId: 'chat1', inbox: null });
      expect(created).toHaveLength(1);
      expect(warn).toHaveBeenCalledTimes(1);
    } finally { warn.mockRestore(); }
  });
});
