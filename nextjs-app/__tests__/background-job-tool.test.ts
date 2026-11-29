/**
 * start_background_job in the code-execution skill: who the job wakes when it ends, and the
 * run_command habits it leaves out (lib/background-jobs.ts). startJob itself is stubbed here;
 * __tests__/background-jobs.test.ts runs real jobs.
 */
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';

const ws = fs.mkdtempSync(path.join(os.tmpdir(), 'bgjob-tool-'));
fs.mkdirSync(path.join(ws, 'selfies_eve'));
process.env.WORKSPACE_ROOT = ws;

const startJob = jest.fn(async (input: { projectFolder: string }) => ({
  ok: true,
  job: { id: 'bj_12345678', state: 'running', log: `${input.projectFolder}/job_logs/bj_12345678.log`, log_tail: '' },
  message: 'Started bj_12345678.',
}));
jest.mock('@/lib/background-jobs', () => ({
  ...jest.requireActual('@/lib/background-jobs'),
  startJob: (input: { projectFolder: string }) => startJob(input),
  ensureJobWatcher: jest.fn(),
}));

const chats: Record<string, { title: string | null; archived: boolean }> = {
  'chat-main': { title: 'Good morning, beautiful. Thank...', archived: false },
  'chat-auto': { title: '[Autonomous] Eve', archived: false },
  'chat-scratch': { title: '[group scratch] Lounge', archived: true },
};
jest.mock('@/lib/db', () => ({
  __esModule: true,
  default: {
    choom: { findUnique: async ({ where }: { where: { id: string } }) => (where.id === 'eve-id' ? { id: 'eve-id' } : null) },
    chat: { findUnique: async ({ where }: { where: { id: string } }) => chats[where.id] ?? null },
    groupRoom: { findUnique: async () => ({ title: 'Lounge' }) },
  },
}));

// eslint-disable-next-line @typescript-eslint/no-require-imports
const Handler = require('@/skills/core/code-execution/handler').default;
const handler = new Handler();

afterAll(() => fs.rmSync(ws, { recursive: true, force: true }));

function ctx(over: Record<string, unknown> = {}) {
  return { choomId: 'eve-id', chatId: 'chat-main', choom: { name: 'Eve' }, settings: {}, ...over };
}

async function startIn(c: Record<string, unknown>, args: Record<string, unknown> = {}) {
  startJob.mockClear();
  const r = await handler.execute(
    { id: 't1', name: 'start_background_job', arguments: { project_folder: 'selfies_eve', command: 'yt-dlp -4 URL', ...args } },
    ctx(c),
  );
  return { r, input: startJob.mock.calls[0]?.[0] as Record<string, unknown> | undefined };
}

describe('start_background_job', () => {
  it('wakes her in her chat with Donny when she started it there', async () => {
    const { r, input } = await startIn({});
    expect(r.error).toBeUndefined();
    expect(input?.origin).toEqual({ kind: 'chat', chat_id: 'chat-main' });
    expect(input).toMatchObject({ choomId: 'eve-id', choomName: 'Eve', projectFolder: 'selfies_eve', command: 'yt-dlp -4 URL' });
    expect(input?.projectDir).toBe(path.join(ws, 'selfies_eve'));
    expect((r.result as { id: string }).id).toBe('bj_12345678');
  });

  it('comes back as a wake-up from a heartbeat, her autonomous chat, or a room (named)', async () => {
    expect((await startIn({ isHeartbeat: true })).input?.origin).toEqual({ kind: 'wake' });
    expect((await startIn({ chatId: 'chat-auto' })).input?.origin).toEqual({ kind: 'wake' });
    expect((await startIn({ chatId: 'chat-scratch', isGroupTurn: true, groupRoomId: 'room-1' })).input?.origin)
      .toEqual({ kind: 'wake', room_id: 'room-1', room_title: 'Lounge' });
  });

  it('wakes nobody from the skill test page (no real Choom)', async () => {
    expect((await startIn({ choomId: 'test', chatId: 'test' })).input?.origin).toEqual({ kind: 'none' });
  });

  it('leaves out nohup and the trailing &, and says so', async () => {
    const { r, input } = await startIn({}, { command: 'nohup yt-dlp -4 URL &' });
    expect(input?.command).toBe('yt-dlp -4 URL');
    expect((r.result as { note: string }).note).toMatch(/^Left out nohup and the & at the end/);
  });

  it('takes the folder from "cd <folder> &&" and refuses what run_command refuses', async () => {
    const { input } = await startIn({}, { project_folder: undefined, command: 'cd selfies_eve && make' });
    expect(input).toMatchObject({ projectFolder: 'selfies_eve', command: 'make' });
    const blocked = await startIn({}, { command: 'sudo make install' });
    expect(blocked.input).toBeUndefined();
    expect(blocked.r.error).toMatch(/Blocked command/);
    const missing = await startIn({}, { project_folder: 'no_such_folder' });
    expect(missing.r.error).toMatch(/doesn't exist/);
  });
});
