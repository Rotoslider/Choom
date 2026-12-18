/**
 * Notes Home Assistant automations leave in the Chooms' inboxes (lib/ha-notes.ts, 2026-12-17).
 */
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { deliverHaNote, WAKE_COOLDOWN_MS, type NoteDeps } from '@/lib/ha-notes';
import type { QueueEntry } from '@/lib/self-followup-store';

let root: string;
let woken: QueueEntry[];
let clock: number;
const chooms = [{ id: 'g1', name: 'Genesis' }, { id: 'a1', name: 'Aloy' }, { id: 'e1', name: 'Eve' }, { id: 'o1', name: 'Optic' }];
const deps = (): NoteDeps => ({
  chooms: async () => chooms, root, queueWake: (e) => { woken.push(e); },
  statePath: path.join(root, 'state.json'), now: () => new Date(clock),
});
const inbox = (name: string) => {
  const d = path.join(root, 'choom_commons', `for_${name}`);
  return fs.existsSync(d) ? fs.readdirSync(d).filter((f) => f.endsWith('.md')).map((f) => fs.readFileSync(path.join(d, f), 'utf-8')) : [];
};

beforeEach(() => {
  root = fs.mkdtempSync(path.join(os.tmpdir(), 'ha-notes-'));
  woken = [];
  clock = Date.parse('2026-12-18T08:36:00Z');
});
afterEach(() => fs.rmSync(root, { recursive: true, force: true }));

test('a note lands in her inbox as a letter from the house, and wake wakes her', async () => {
  const r = await deliverHaNote({ to: 'genesis', title: 'Battery alarm', text: 'Battery offline fired at 01:36', wake: true, from: 'Genesis: Battery alarm note' }, deps());
  expect(r).toEqual({ delivered: ['Genesis'], woke: ['Genesis'], held: [] });
  const [letter] = inbox('genesis');
  expect(letter).toContain('Battery offline fired at 01:36');
  expect(letter).toContain('not a message from Donny');
  expect(woken).toHaveLength(1);
  expect(woken[0]).toMatchObject({ choom_id: 'g1', choom_name: 'Genesis', from: 'ha_note', status: 'pending', consumed: false });
  expect(woken[0].prompt).toContain('Battery alarm: Battery offline fired at 01:36');
  expect(woken[0].prompt).toContain('check_inbox');
});

test('a flapping sensor leaves every note but wakes her at most once per cooldown', async () => {
  await deliverHaNote({ to: 'genesis', text: 'one', wake: true }, deps());
  clock += 60_000;
  const second = await deliverHaNote({ to: 'genesis', text: 'two', wake: true }, deps());
  expect(second).toEqual({ delivered: ['Genesis'], woke: [], held: ['Genesis'] });
  clock += WAKE_COOLDOWN_MS;
  await deliverHaNote({ to: 'genesis', text: 'three', wake: true }, deps());
  expect(woken.map((w) => w.prompt.match(/"(\w+)"/)?.[1])).toEqual(['one', 'three']);
  expect(inbox('genesis')).toHaveLength(3);
});

test('to several, to all, to nobody; no wake unless asked', async () => {
  expect((await deliverHaNote({ to: 'Genesis, aloy', text: 'x' }, deps())).delivered).toEqual(['Genesis', 'Aloy']);
  expect((await deliverHaNote({ to: 'all', text: 'y' }, deps())).delivered).toEqual(['Genesis', 'Aloy', 'Eve', 'Optic']);
  expect(woken).toHaveLength(0);
  expect((await deliverHaNote({ to: 'bob', text: 'z' }, deps())).skipped).toMatch(/nobody named/);
  expect((await deliverHaNote({ to: 'genesis', text: '   ' }, deps())).skipped).toBe('no text');
  expect(inbox('eve')).toHaveLength(1);
});

test('control characters are taken out and long text is cut', async () => {
  await deliverHaNote({ to: 'eve', text: `a\u0007b\u001b[31mc${'x'.repeat(3000)}` }, deps());
  const [letter] = inbox('eve');
  expect(letter).toContain('ab[31mc');
  expect(letter).not.toContain('\u0007');
  expect(letter.length).toBeLessThan(2500);
});

describe('Donny at the desk: the note goes into her chat he has open (2026-12-17)', () => {
  const chatDeps = (over: Partial<NoteDeps> = {}) => {
    const notes: Array<{ choomId: string; chatId: string; note: string }> = [];
    let busy = false;
    const d: NoteDeps = {
      ...deps(), retryMs: 1, maxWaitMs: 200,
      atHerChat: async (id) => (id === 'g1' ? 'chat-g' : null),
      choomBusy: () => busy,
      chatNote: async (a) => { notes.push(a); return 'Bank looks fine.'; },
      ...over,
    };
    return { d, notes, setBusy: (b: boolean) => { busy = b; } };
  };

  test('at her chat: the note goes there, not to a wake-up', async () => {
    const { d, notes } = chatDeps();
    const r = await deliverHaNote({ to: 'genesis', text: 'Battery offline', wake: true }, d);
    await r.finished;
    expect(r.inChat).toEqual(['Genesis']);
    expect(woken).toHaveLength(0);
    expect(notes).toHaveLength(1);
    expect(notes[0].chatId).toBe('chat-g');
    expect(notes[0].note).toMatch(/^\[From the house: .*He is at his desk with this chat open, so answer here\.\]\n\nHome Assistant left a note/);
  });

  test('not at her chat (or at a sister\'s): a wake-up, as before', async () => {
    const { d, notes } = chatDeps();
    const r = await deliverHaNote({ to: 'aloy', text: 'x', wake: true }, d);
    expect(r.inChat).toBeUndefined();
    expect(woken.map((w) => w.choom_name)).toEqual(['Aloy']);
    expect(notes).toHaveLength(0);
  });

  test('she is in another turn: it waits, then goes to the chat', async () => {
    const { d, notes, setBusy } = chatDeps();
    setBusy(true);
    const r = await deliverHaNote({ to: 'genesis', text: 'x', wake: true }, d);
    setTimeout(() => setBusy(false), 20);
    await r.finished;
    expect(notes).toHaveLength(1);
    expect(woken).toHaveLength(0);
  });

  test('still busy at the end of the wait, or the chat turn fails: a wake-up instead', async () => {
    const busy = chatDeps({ maxWaitMs: 10 });
    busy.setBusy(true);
    await (await deliverHaNote({ to: 'genesis', text: 'x', wake: true }, busy.d)).finished;
    expect(woken).toHaveLength(1);
    clock += WAKE_COOLDOWN_MS;
    const failing = chatDeps({ chatNote: async () => { throw new Error('chat answered 500'); } });
    jest.spyOn(console, 'warn').mockImplementation(() => {});
    await (await deliverHaNote({ to: 'genesis', text: 'y', wake: true }, failing.d)).finished;
    expect(woken).toHaveLength(2);
  });
});
