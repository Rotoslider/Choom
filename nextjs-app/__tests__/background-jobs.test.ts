/**
 * Background jobs (lib/background-jobs.ts + scripts/background-job-runner.mjs), 2026-11-29.
 *
 * Real jobs: the runner is started as it is in the app, its command runs in bash, and it tells a
 * stand-in for the app (a local HTTP server here) when the command ends. The wake itself is
 * given fake hands (WakeDeps), so nothing reaches the live app, a chat or Donny's phone.
 */
import * as fs from 'fs';
import * as http from 'http';
import * as os from 'os';
import * as path from 'path';
import { execFileSync } from 'child_process';
import type { AddressInfo } from 'net';

jest.setTimeout(30_000);

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'bgjobs-'));
process.env.CHOOM_BACKGROUND_JOBS_DIR = path.join(tmp, 'jobs');
const projectDir = path.join(tmp, 'selfies_test');
fs.mkdirSync(projectDir, { recursive: true });

// The stand-in for the app: records the runner's calls and answers "taken".
const calls: string[] = [];
let server: http.Server;
beforeAll(async () => {
  server = http.createServer((req, res) => {
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', () => {
      try { calls.push(JSON.parse(body).id); } catch { /* ignore */ }
      res.setHeader('Content-Type', 'application/json');
      res.end(JSON.stringify({ taken: true }));
    });
  });
  await new Promise<void>((r) => server.listen(0, '127.0.0.1', () => r()));
  process.env.CHOOM_APP_URL = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});
afterAll(async () => {
  await new Promise<void>((r) => server.close(() => r()));
  fs.rmSync(tmp, { recursive: true, force: true });
});

// eslint-disable-next-line @typescript-eslint/no-require-imports
const jobs = require('@/lib/background-jobs') as typeof import('@/lib/background-jobs');

function fakeDeps(over: Partial<import('@/lib/background-jobs').WakeDeps> = {}) {
  const notes: Array<{ choomId: string; chatId: string; note: string }> = [];
  const phone: string[] = [];
  const wakes: import('@/lib/self-followup-store').QueueEntry[] = [];
  const deps: import('@/lib/background-jobs').WakeDeps = {
    choomBusy: () => false,
    chatOpen: () => false,
    chatNote: async (a) => { notes.push(a); return 'The video is downloaded and plays fine.'; },
    toPhone: async ({ text }) => { phone.push(text); },
    queueWake: (e) => { wakes.push(e); },
    ...over,
  };
  return { deps, notes, phone, wakes };
}

async function until<T>(get: () => T | undefined | false, ms = 15_000): Promise<T> {
  const end = Date.now() + ms;
  for (;;) {
    const v = get();
    if (v) return v;
    if (Date.now() > end) throw new Error('timed out waiting');
    await new Promise((r) => setTimeout(r, 100));
  }
}

function start(command: string, extra: Partial<import('@/lib/background-jobs').StartInput> = {}, waitMs = 200) {
  return jobs.startJob({
    choomId: 'eve-id', choomName: 'Eve', projectFolder: 'selfies_test', projectDir,
    command, shellCommand: command, origin: { kind: 'chat', chat_id: 'chat-1' }, ...extra,
  }, { waitMs, notifyRetryMs: 200 });
}

function stateOf(id: string) {
  return jobs.listJobs('eve-id', { id })[0];
}

function pgrep(pattern: string): string {
  try { return execFileSync('pgrep', ['-f', pattern], { encoding: 'utf-8' }).trim(); } catch { return ''; }
}

describe('a job in her chat with Donny', () => {
  it('runs on its own, keeps a log, says when it ends, and wakes her in that chat', async () => {
    const started = await start('echo hello; sleep 1; echo the-file-is-saved', { label: 'Test download', whenDone: 'tell Donny where it is' });
    expect(started.ok).toBe(true);
    if (!started.ok) return;
    const id = started.job.id;
    expect(started.job.state).toBe('running');
    expect(started.message).toMatch(/woken when it ends, here in this chat/);
    expect(started.job.log).toBe(`selfies_test/job_logs/${id}.log`);

    await until(() => calls.includes(id));
    const ended = stateOf(id);
    expect(ended.state).toBe('finished');
    expect(ended.exit_code).toBe(0);
    expect(ended.log_tail).toBe('hello\nthe-file-is-saved');

    const { deps, notes, phone } = fakeDeps();
    const d = jobs.deliverJob(id, deps);
    expect(d.taken).toBe(true);
    await d.finished;
    expect(notes).toHaveLength(1);
    expect(notes[0].chatId).toBe('chat-1');
    expect(notes[0].note).toMatch(/^\[Note from the house, not from Donny: your background job bj_[0-9a-f]{8} \("Test download"\) finished \(exit code 0\)/);
    expect(notes[0].note).toContain('the-file-is-saved');
    expect(notes[0].note).toContain('What you wanted to do when it ended: tell Donny where it is');
    expect(notes[0].note).toContain('your answer also goes to his phone');
    // Nobody had the chat open: her answer goes to his phone too.
    expect(phone).toEqual(['The video is downloaded and plays fine.']);

    // Once only, however many times it's asked.
    expect(jobs.deliverJob(id, deps)).toEqual({ taken: true, why: 'already taken' });
    expect(jobs.sweepJobs(deps)).toEqual([]);
    expect(notes).toHaveLength(1);
  });

  it('with the chat open on screen, or a quiet answer, nothing goes to his phone', async () => {
    for (const over of [{ chatOpen: () => true }, { chatNote: async () => '(quiet)' }]) {
      const started = await start('sleep 0.6; echo ok');
      if (!started.ok) throw new Error(started.error);
      const id = started.job.id;
      await until(() => calls.includes(id));
      const { deps, notes, phone } = fakeDeps(over);
      const d = jobs.deliverJob(id, deps);
      expect(d.why).toBe('note in her chat');
      await d.finished;
      if ('chatOpen' in over) expect(notes[0].note).toContain('He is at this chat right now.');
      expect(phone).toEqual([]);
    }
  });

  it('waits while she is in another turn', async () => {
    const started = await start('sleep 0.6; echo done');
    if (!started.ok) throw new Error(started.error);
    const id = started.job.id;
    await until(() => stateOf(id).state === 'finished');
    let busy = true;
    const { deps, notes } = fakeDeps({ choomBusy: () => busy });
    expect(jobs.deliverJob(id, deps)).toEqual({ taken: false, why: 'Eve is in another turn' });
    busy = false;
    const d = jobs.deliverJob(id, deps);
    expect(d.taken).toBe(true);
    await d.finished;
    expect(notes).toHaveLength(1);
  });

  it('a chat turn that fails becomes a wake-up, so the end still reaches her', async () => {
    const started = await start('sleep 0.5; echo x');
    if (!started.ok) throw new Error(started.error);
    const id = started.job.id;
    await until(() => stateOf(id).state === 'finished');
    const { deps, wakes } = fakeDeps({ chatNote: async () => { throw new Error('chat answered 500'); } });
    await jobs.deliverJob(id, deps).finished;
    expect(wakes).toHaveLength(1);
    expect(wakes[0].prompt).toContain('that turn failed: chat answered 500');
    expect(wakes[0].choom_id).toBe('eve-id');
  });
});

describe('ending', () => {
  it('a command that fails at once is told in the start call, and wakes nobody later', async () => {
    const started = await start('echo nope >&2; exit 3', {}, 3_000);
    if (!started.ok) throw new Error(started.error);
    expect(started.job.state).toBe('failed');
    expect(started.job.exit_code).toBe(3);
    expect(started.job.log_tail).toBe('nope');
    expect(started.message).toMatch(/failed \(exit code 3\).*no wake-up for it/);
    const { deps, notes, wakes } = fakeDeps();
    expect(jobs.deliverJob(started.job.id, deps).why).toBe('already taken');
    expect(notes.length + wakes.length).toBe(0);
  });

  it('a job from a room comes back as her own wake-up, told which room', async () => {
    const started = await start('sleep 1; exit 3', { origin: { kind: 'wake', room_id: 'room-1', room_title: 'Lounge' } });
    if (!started.ok) throw new Error(started.error);
    const id = started.job.id;
    await until(() => calls.includes(id));
    const { deps, wakes, notes } = fakeDeps();
    expect(jobs.deliverJob(id, deps)).toEqual({ taken: true, why: 'wake-up queued' });
    expect(notes).toHaveLength(0);
    expect(wakes).toHaveLength(1);
    // from: the bridge holds it while Donny is talking with her, rather than dropping it.
    expect(wakes[0]).toMatchObject({ choom_id: 'eve-id', choom_name: 'Eve', status: 'pending', consumed: false, from: 'background_job' });
    expect(Date.parse(wakes[0].trigger_at)).toBeLessThanOrEqual(Date.now());
    expect(wakes[0].prompt).toMatch(/failed \(exit code 3\)/);
    expect(wakes[0].prompt).toContain('You started it in the room "Lounge"');
    expect(wakes[0].prompt).toContain('talk_with_sisters');
  });

  it('stop ends the job and everything it started, with no wake-up', async () => {
    const started = await start('sleep 7771 & sleep 7772; wait');
    if (!started.ok) throw new Error(started.error);
    const id = started.job.id;
    // Both sleeps (pgrep -f also sees the job's own bash line, which names them).
    await until(() => pgrep('^sleep 777[12]$').split('\n').filter(Boolean).length === 2);
    expect(jobs.stopJob('someone-else', id).ok).toBe(false);
    const r = jobs.stopJob('eve-id', id);
    expect(r.ok).toBe(true);
    await until(() => stateOf(id).state === 'stopped');
    await until(() => pgrep('sleep 777[12]') === '');
    const { deps, notes, wakes } = fakeDeps();
    expect(jobs.deliverJob(id, deps).taken).toBe(true);
    expect(notes.length + wakes.length).toBe(0);
  });

  it('a job over its time limit is stopped and says so', async () => {
    const started = await start('sleep 7773', { maxHours: 1 / 3600 });
    if (!started.ok) throw new Error(started.error);
    const id = started.job.id;
    await until(() => stateOf(id).state === 'timed_out');
    expect(stateOf(id).outcome).toBe('was stopped at its time limit (1 second)');
    await until(() => pgrep('sleep 7773') === '');
  });

  it('a job may run up to three days; one that does not say stops at 12 hours', async () => {
    const spec = (id: string) => JSON.parse(fs.readFileSync(path.join(process.env.CHOOM_BACKGROUND_JOBS_DIR!, id, 'job.json'), 'utf-8'));
    const long = await start('sleep 7774', { maxHours: 500 });
    if (!long.ok) throw new Error(long.error);
    expect(spec(long.job.id).max_hours).toBe(72);
    const plain = await start('sleep 7775');
    if (!plain.ok) throw new Error(plain.error);
    expect(spec(plain.job.id).max_hours).toBe(12);
    for (const id of [long.job.id, plain.job.id]) jobs.stopJob('eve-id', id);
    await until(() => pgrep('sleep 777[45]') === '');
  });

  it("a runner that died without a result counts as lost, and she's told", async () => {
    const id = 'bj_0000dead';
    const dir = path.join(process.env.CHOOM_BACKGROUND_JOBS_DIR!, id);
    fs.mkdirSync(dir, { recursive: true });
    const deadPid = Number(execFileSync('bash', ['-c', 'sleep 0 & echo $!'], { encoding: 'utf-8' }).trim());
    await new Promise((r) => setTimeout(r, 200));
    fs.writeFileSync(path.join(dir, 'job.json'), JSON.stringify({
      id, choom_id: 'eve-id', choom_name: 'Eve', label: 'old render', command: 'render', shell_command: 'render',
      project_folder: 'selfies_test', cwd: projectDir, log_path: path.join(projectDir, 'job_logs', `${id}.log`),
      log_rel: `selfies_test/job_logs/${id}.log`, max_hours: 12, max_ms: 12 * 3_600_000,
      created_at: new Date(Date.now() - 60_000).toISOString(), origin: { kind: 'chat', chat_id: 'chat-1' }, notify_url: '',
    }));
    fs.writeFileSync(path.join(dir, 'run.json'), JSON.stringify({ runner_pid: deadPid, pid: deadPid, started_at: new Date(Date.now() - 50_000).toISOString() }));
    expect(stateOf(id).state).toBe('lost');
    const { deps, notes } = fakeDeps();
    const swept = jobs.sweepJobs(deps).find((d) => d.why === 'note in her chat');
    await swept?.finished;
    expect(notes.find((n) => n.note.includes(id))?.note).toContain('stopped without reporting back');
  });
});

describe('limits and habits', () => {
  it('three at once, no more', async () => {
    const ids: string[] = [];
    for (let i = 0; i < 3; i++) {
      const s = await start(`sleep 777${4 + i}`, { choomId: 'aloy-id', choomName: 'Aloy' });
      if (!s.ok) throw new Error(s.error);
      ids.push(s.job.id);
    }
    const fourth = await start('sleep 7779', { choomId: 'aloy-id', choomName: 'Aloy' });
    expect(fourth.ok).toBe(false);
    if (!fourth.ok) expect(fourth.error).toMatch(/already have 3 background jobs running/);
    for (const id of ids) expect(jobs.stopJob('aloy-id', id).ok).toBe(true);
    await until(() => pgrep('sleep 777[456]') === '');
  });

  it('the runner is nobody\'s child, so an app restart leaves it running', async () => {
    const started = await start('sleep 2');
    if (!started.ok) throw new Error(started.error);
    const run = JSON.parse(fs.readFileSync(path.join(process.env.CHOOM_BACKGROUND_JOBS_DIR!, started.job.id, 'run.json'), 'utf-8'));
    const ps = (pid: number, field: string) => execFileSync('ps', ['-o', `${field}=`, '-p', String(pid)], { encoding: 'utf-8' }).trim();
    expect(ps(run.runner_pid, 'ppid')).toBe('1');
    expect(ps(run.runner_pid, 'pgid')).not.toBe(ps(process.pid, 'pgid'));
    expect(ps(run.pid, 'pgid')).toBe(String(run.pid)); // the command leads its own group
    await until(() => calls.includes(started.job.id));
  });

  it('nohup and a trailing & are left out; && stays', () => {
    expect(jobs.cleanJobCommand('nohup yt-dlp -4 URL > dl.log 2>&1 &')).toEqual({
      command: 'yt-dlp -4 URL > dl.log 2>&1',
      note: 'Left out nohup and the & at the end: the job runs in the background already, and you are woken when the command itself ends.',
    });
    expect(jobs.cleanJobCommand('make && make install')).toEqual({ command: 'make && make install' });
    expect(jobs.cleanJobCommand('python train.py &').command).toBe('python train.py');
  });

  it("the log's end reads as the terminal left it", () => {
    const f = path.join(tmp, 'progress.log');
    fs.writeFileSync(f, '[download]   1.0%\r[download]  50.0%\r[download] 100.0%\n\x1b[32mdone\x1b[0m\n\n');
    expect(jobs.logTail(f)).toBe('[download] 100.0%\ndone');
    expect(jobs.logTail(path.join(tmp, 'missing.log'))).toBe('');
  });
});

describe('her answer from the chat stream', () => {
  const stream = (lines: string[]) => new ReadableStream<Uint8Array>({
    start(c) {
      for (const l of lines) c.enqueue(new TextEncoder().encode(l));
      c.close();
    },
  });
  it('takes the done copy over the streamed text', async () => {
    const ev = (o: object) => `data: ${JSON.stringify(o)}\n\n`;
    await expect(jobs.readReply(stream([ev({ type: 'content', content: 'Hel' }), ev({ type: 'content', content: 'lo!!' }), ev({ type: 'done', content: 'Hello!' })]))).resolves.toBe('Hello!');
    await expect(jobs.readReply(stream([ev({ type: 'content', content: 'abcdef' }), ev({ type: 'retract_partial', length: 3 })]))).resolves.toBe('abc');
    await expect(jobs.readReply(stream([ev({ type: 'error', error: 'model down' })]))).rejects.toThrow('model down');
  });
});
