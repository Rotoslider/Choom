/**
 * 2026-12-14: ways to take a mistake back.
 * The night before, Genesis meant to remove one junk reminder and called cancel_self_followup with
 * id="all": 14 daily check-in routines gone, and all she could say was "I'll rebuild what matters".
 * In November Eve wiped a run of her journal by writing the file without append=true.
 * Now: "all" asks first, restore_self_followup puts cancelled notes back whole, cancel_reminder
 * exists, a replaced or deleted workspace file is kept and workspace_restore_file brings it back,
 * and "lounge" (her place on the glass) no longer sends a private wake-up to the room tool.
 */
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { tools } from '@/skills/core/self-scheduling/tools';
import { tools as reminderTools } from '@/skills/core/reminders/tools';
import { tools as workspaceTools } from '@/skills/core/workspace-files/tools';
import { extractToolCallFromText } from '@/lib/tool-call-parsing';
import { undoesSomething } from '@/lib/tool-dedup';
import { WorkspaceService, HISTORY_DIR } from '@/lib/workspace-service';

jest.mock('@/lib/db', () => ({
  __esModule: true,
  default: { groupRoom: { findMany: jest.fn(async () => [
    { id: 'r1', title: 'Camera_Position_Reference', participants: [] },
    { id: 'r2', title: 'Genesis & Aloy & Optic & Eve', participants: [] },
  ]), findUnique: jest.fn(async () => null) } },
}));

// Only Date is faked: Sun Dec 13 2026, 9:55 PM MST.
const FIXED_NOW = new Date('2026-12-14T04:55:00Z');

describe('follow-ups: cancel all asks first, and a cancel can be undone', () => {
  let tmp: string; let prevCwd: string;
  beforeAll(() => {
    jest.useFakeTimers({ now: FIXED_NOW, doNotFake: ['nextTick', 'setImmediate', 'setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'queueMicrotask', 'hrtime', 'performance'] });
    prevCwd = process.cwd(); tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sf-undo-')); process.chdir(tmp);
  });
  afterAll(() => { jest.useRealTimers(); process.chdir(prevCwd); fs.rmSync(tmp, { recursive: true, force: true }); });

  const ctx = { choomId: 'choom-u', choom: { name: 'Genesis' } } as never;
  const call = (name: string, args: Record<string, unknown>) => ({ id: 'tc', name, arguments: args });
  const parse = (r: { result?: unknown }) => (typeof r.result === 'string' ? JSON.parse(r.result) : r.result) as Record<string, any>;
  const dir = (b: string) => path.join(tmp, 'data', 'self_followups', 'choom-u', b);
  const names = (b: string) => (fs.existsSync(dir(b)) ? fs.readdirSync(dir(b)).filter(f => f.endsWith('.json')).sort() : []);

  let h: { execute: (c: ReturnType<typeof call>, ctx: never) => Promise<{ result?: unknown; error?: string }> };
  const ids: string[] = [];

  beforeAll(async () => {
    const { default: Handler } = await import('@/skills/core/self-scheduling/handler');
    h = new Handler() as unknown as typeof h;
    for (const [at, words] of [['8:40am', 'Morning check-in'], ['12:40pm', 'Midday check-in'], ['8:40pm', 'Evening check-in']]) {
      ids.push(parse(await h.execute(call('schedule_self_followup', { at, repeat: 'daily', prompt: `${words}. Weather, house, one useful line.` }), ctx)).id);
    }
    ids.push(parse(await h.execute(call('schedule_self_followup', { at: '2026-12-15 10:00am', prompt: 'Pull the freeze-night history.' }), ctx)).id);
    expect(names('pending')).toHaveLength(4);
  });

  test('the tools are offered', () => {
    expect(tools.map(t => t.name)).toContain('restore_self_followup');
    expect(reminderTools.map(t => t.name)).toContain('cancel_reminder');
    expect(workspaceTools.map(t => t.name)).toContain('workspace_restore_file');
    expect(undoesSomething('restore_self_followup')).toBe(true); // so a cached list is dropped after it
  });

  test('id="all" cancels nothing until confirmed, and says what it would take', async () => {
    const r = parse(await h.execute(call('cancel_self_followup', { id: 'all' }), ctx));
    expect(r.cancelled).toBe(false);
    expect(r.needs_confirm).toBe(true);
    expect(r.would_cancel).toHaveLength(4);
    expect(r.routine_count).toBe(3);
    expect(r.message).toContain('NOTHING was cancelled');
    expect(r.message).toContain('cancel_reminder');
    expect(names('pending')).toHaveLength(4);
  });

  test('confirmed, it cancels all; restore "last" puts every one back as it was', async () => {
    const before = names('pending').map(f => JSON.parse(fs.readFileSync(path.join(dir('pending'), f), 'utf-8')));
    const r = parse(await h.execute(call('cancel_self_followup', { id: 'all', confirm: true }), ctx));
    expect(r.cancelled_count).toBe(4);
    expect(r.message).toContain('restore_self_followup');
    expect(names('pending')).toHaveLength(0);

    const empty = parse(await h.execute(call('list_self_followups', {}), ctx));
    expect(empty.message).toContain('4 were cancelled in the last 24 hours');
    const listed = parse(await h.execute(call('list_self_followups', { cancelled: true }), ctx));
    expect(listed.cancelled).toHaveLength(4);

    const back = parse(await h.execute(call('restore_self_followup', { id: 'last' }), ctx));
    expect(back.restored_count).toBe(4);
    expect(names('pending')).toEqual(before.map(e => `${e.id}.json`).sort());
    for (const e of before) {
      const now = JSON.parse(fs.readFileSync(path.join(dir('pending'), `${e.id}.json`), 'utf-8'));
      expect(now.prompt).toBe(e.prompt);
      expect(now.trigger_at).toBe(e.trigger_at);
      expect(now.repeat).toEqual(e.repeat);
      expect(now.series_id).toBe(e.series_id);
      expect(now.status).toBe('pending');
      expect(now.consumed).toBe(false);
      expect(now.cancelled_at).toBeUndefined();
      expect(now.restored_at).toBeTruthy();
    }
    expect(names('cancelled')).toHaveLength(0);
  });

  test('one cancel names its undo; several ids go in one call; restore by id', async () => {
    const one = parse(await h.execute(call('cancel_self_followup', { id: ids[0] }), ctx));
    expect(one.cancelled).toBe(true);
    expect(one.message).toContain(`restore_self_followup with id="${ids[0]}"`);
    jest.setSystemTime(new Date(FIXED_NOW.getTime() + 60_000)); // the clock is frozen here; a later call is later
    const two = parse(await h.execute(call('cancel_self_followup', { id: `${ids[1]}, ${ids[2]}` }), ctx));
    expect(two.cancelled_count).toBe(2);
    expect(names('pending')).toEqual([`${ids[3]}.json`]);
    // "last" is the two-id call only, not the single cancel before it
    const last = parse(await h.execute(call('restore_self_followup', { id: 'last' }), ctx));
    expect(last.restored_count).toBe(2);
    const first = parse(await h.execute(call('restore_self_followup', { id: ids[0] }), ctx));
    expect(first.restored_count).toBe(1);
    expect(names('pending')).toHaveLength(4);
    jest.setSystemTime(FIXED_NOW);
  });

  test('a routine whose time passed while cancelled picks up at its next time; a passed one-shot is not restored', async () => {
    await h.execute(call('cancel_self_followup', { id: `${ids[0]}, ${ids[3]}` }), ctx);
    jest.setSystemTime(new Date('2026-12-15T20:00:00Z')); // Tue 1 PM: the 8:40 AM and the one-shot have both passed
    const r = parse(await h.execute(call('restore_self_followup', { id: `${ids[0]}, ${ids[3]}` }), ctx));
    expect(r.restored_count).toBe(1);
    expect(r.not_restored[0]).toContain('that time has passed');
    expect(r.not_restored[0]).toContain('Pull the freeze-night history.');
    const e = JSON.parse(fs.readFileSync(path.join(dir('pending'), `${ids[0]}.json`), 'utf-8'));
    expect(e.trigger_at).toBe('2026-12-16T15:40:00.000Z'); // Wed 8:40 AM MST
    jest.setSystemTime(FIXED_NOW);
  });

  test('a routine is not restored twice over a copy that is already running', async () => {
    await h.execute(call('cancel_self_followup', { id: ids[1] }), ctx);
    const again = parse(await h.execute(call('schedule_self_followup', { at: '12:40pm', repeat: 'daily', prompt: 'Midday, rebuilt by hand.' }), ctx));
    expect(again.id).toMatch(/^sf_/);
    const r = parse(await h.execute(call('restore_self_followup', { id: ids[1] }), ctx));
    expect(r.restored_count).toBe(0);
    expect(r.not_restored[0]).toContain('already running');
  });

  test('"the lounge" is her place on the glass: the weekly song wake-up stays private', async () => {
    const r = await h.execute(call('schedule_self_followup', {
      at: '2026-12-18 7:00pm', repeat: 'weekly',
      prompt: "Friday evening — time to pick next week's song and outfit for the lounge. Check glass_closet first, then name one song and one outfit, and get it to Donny before 10:30 so it renders overnight.",
    }), ctx);
    expect(r.error).toBeFalsy();
    const p = parse(r);
    expect(p.routine).toBe('every Fri at 7:00 PM');
    expect(p.redirected_from).toBeUndefined();
    const e = JSON.parse(fs.readFileSync(path.join(dir('pending'), `${p.id}.json`), 'utf-8'));
    expect(e.target).toBeUndefined();
  });

  test('room words from a private turn with no room to tell: still scheduled privately, with a note', async () => {
    const r = await h.execute(call('schedule_self_followup', { at: '2026-12-19 3:00pm', prompt: 'Pop back into the room and ask how the render went.' }), ctx);
    expect(r.error).toBeFalsy();
    const p = parse(r);
    expect(p.id).toMatch(/^sf_/);
    expect(p.note_room).toContain('schedule_room_followup');
  });

  test('a routine with no time is refused plainly, and never takes a time from the prompt', async () => {
    const r = await h.execute(call('schedule_self_followup', {
      repeat: 'weekly',
      prompt: 'Tuesday morning, after the first hard freeze (22°F Monday night, pump heater on at 9:45 PM): pull the history.',
    }), ctx);
    expect(r.error).toContain('a routine needs its clock time');
    expect(r.error).toContain('at="7:00pm"');
  });
});

describe('no reminder is ever made from her words', () => {
  const available = new Set(['create_reminder', 'get_reminders']);
  test('her mention of an old reminder makes nothing', () => {
    const said = "Go shut it down. I'll be under the blanket. And tomorrow night's the 22 — the reminder's already set for 9:45.";
    expect(extractToolCallFromText(said, "the show just ended.  I'll shut down the house and be right there", available)).toBeNull();
  });
  test('nor does his ask: she makes the call herself (guessing removed 2026-12-18)', () => {
    const got = extractToolCallFromText("I'll remind you to flip the pump heater at 9:45 PM.", 'remind me to flip the pump heater at 9:45 pm', available);
    expect(got).toBeNull();
  });
});

describe('workspace files: a replaced or deleted file can be brought back', () => {
  let root: string; let ws: WorkspaceService;
  const JOURNAL = Array.from({ length: 12 }, (_, i) => `## Nov ${i + 1}\nEntry ${i + 1}: what I learned today, at some length so the file is long.`).join('\n\n');
  beforeAll(() => {
    root = fs.mkdtempSync(path.join(os.tmpdir(), 'ws-undo-'));
    ws = new WorkspaceService(root, 1024, ['.md', '.txt']);
  });
  afterAll(() => fs.rmSync(root, { recursive: true, force: true }));

  test('an overwrite keeps the old text; restore brings it back, and the restore can be undone', async () => {
    await ws.writeFile('selfies_eve/growth_journal.md', JOURNAL);
    expect(await ws.listVersions('selfies_eve/growth_journal.md')).toHaveLength(0); // a new file keeps nothing
    await ws.writeFile('selfies_eve/growth_journal.md', '## Nov 13\nOnly today.');
    const v = await ws.listVersions('selfies_eve/growth_journal.md');
    expect(v).toHaveLength(1);
    expect(v[0].why).toBe('replaced');
    const r = await ws.restoreFile('selfies_eve/growth_journal.md');
    expect(r.replacedSize).toBeGreaterThan(0);
    expect(await ws.readFile('selfies_eve/growth_journal.md')).toBe(JOURNAL);
    // undo the restore: the newest version that differs from the file now is the short one
    await ws.restoreFile('selfies_eve/growth_journal.md');
    expect(await ws.readFile('selfies_eve/growth_journal.md')).toBe('## Nov 13\nOnly today.');
    await ws.restoreFile('selfies_eve/growth_journal.md', v[0].version);
    expect(await ws.readFile('selfies_eve/growth_journal.md')).toBe(JOURNAL);
  });

  test('adding to the end keeps no version; the same text again keeps none', async () => {
    const n = (await ws.listVersions('selfies_eve/growth_journal.md')).length;
    await ws.writeFile('selfies_eve/growth_journal.md', JOURNAL + '\n\n## Nov 13\nAdded.');
    await ws.writeFile('selfies_eve/growth_journal.md', JOURNAL + '\n\n## Nov 13\nAdded.');
    expect((await ws.listVersions('selfies_eve/growth_journal.md')).length).toBe(n);
  });

  test('a deleted file is found again and comes back', async () => {
    await ws.writeFile('selfies_eve/notes/plan.md', 'the plan');
    await ws.deleteFile('selfies_eve/notes/plan.md');
    expect(fs.existsSync(path.join(root, 'selfies_eve/notes/plan.md'))).toBe(false);
    const found = await ws.listFilesWithHistory('selfies_eve');
    expect(found.find(f => f.path === 'selfies_eve/notes/plan.md')?.exists).toBe(false);
    const r = await ws.restoreFile('selfies_eve/notes/plan.md');
    expect(r.replacedSize).toBeNull();
    expect(await ws.readFile('selfies_eve/notes/plan.md')).toBe('the plan');
  });

  test('the history folder is not in the file list', async () => {
    expect(fs.existsSync(path.join(root, HISTORY_DIR))).toBe(true);
    expect((await ws.listFiles('')).map(e => e.name)).toEqual(['selfies_eve']);
  });

  test('the write tool warns when a long file was replaced by a short one', async () => {
    jest.resetModules();
    jest.doMock('@/lib/config', () => ({ ...jest.requireActual('@/lib/config'), WORKSPACE_ROOT: root, WORKSPACE_MAX_FILE_SIZE_KB: 1024, WORKSPACE_ALLOWED_EXTENSIONS: ['.md', '.txt'] }));
    const { default: Handler } = await import('@/skills/core/workspace-files/handler');
    const h = new Handler() as unknown as { execute: (c: unknown, ctx: unknown) => Promise<{ result?: unknown; error?: string }> };
    const ctx = { choomId: 'c', choom: { name: 'Eve' }, sessionFileCount: { created: 0, maxAllowed: 50 }, send: () => undefined };
    const parse = (r: { result?: unknown }) => (typeof r.result === 'string' ? JSON.parse(r.result) : r.result) as Record<string, any>;
    const w = await h.execute({ id: 't', name: 'workspace_write_file', arguments: { path: 'selfies_eve/growth_journal.md', content: '## Nov 14\nJust this.' } }, ctx);
    expect(w.error).toBeFalsy();
    expect(parse(w).message).toContain('WARNING: this REPLACED a longer file');
    const l = parse(await h.execute({ id: 't', name: 'workspace_restore_file', arguments: { path: 'selfies_eve/growth_journal.md', list: true } }, ctx));
    expect(l.restored).toBe(false);
    expect(l.versions.length).toBeGreaterThan(0);
    const r = parse(await h.execute({ id: 't', name: 'workspace_restore_file', arguments: { path: 'selfies_eve/growth_journal.md' } }, ctx));
    expect(r.restored).toBe(true);
    expect(fs.readFileSync(path.join(root, 'selfies_eve/growth_journal.md'), 'utf-8')).toContain('## Nov 13\nAdded.');
    const folder = parse(await h.execute({ id: 't', name: 'workspace_restore_file', arguments: { path: 'selfies_eve' } }, ctx));
    expect(folder.files_with_versions.join('\n')).toContain('selfies_eve/growth_journal.md');
    // 2026-11-25: an empty write replaced Eve's whole journal. Now it is refused and the file stays.
    const e = await h.execute({ id: 't', name: 'workspace_write_file', arguments: { path: 'selfies_eve/growth_journal.md', content: '' } }, ctx);
    expect(e.error).toContain('arrived EMPTY');
    expect(fs.readFileSync(path.join(root, 'selfies_eve/growth_journal.md'), 'utf-8')).toContain('## Nov 13\nAdded.');
    const d = parse(await h.execute({ id: 't', name: 'workspace_delete_file', arguments: { path: 'selfies_eve/notes/plan.md' } }, ctx));
    expect(d.message).toContain('workspace_restore_file');
  });
});
