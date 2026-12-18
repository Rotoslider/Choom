/**
 * Background jobs for the Chooms: start_background_job, check_background_jobs and
 * stop_background_job (skills/core/code-execution), 2026-11-29.
 *
 * Donny: "I know you can setup things to watch a process and it notify you when its done. Good
 * for long runs in the background. Do the chooms have that ability." They didn't. That morning Eve
 * started a 1080p download with `nohup … &`, then slept 60, 180 and 90 seconds inside her turn to
 * look at it: 8 rounds and 6½ minutes with her chat busy, and one command can wait 10 minutes at
 * most.
 *
 * Now the job runs in scripts/background-job-runner.mjs, apart from the app (an app restart doesn't
 * end it), and when it ends she is woken with its exit code and the end of its log:
 *  - started in her 1:1 chat with Donny (web, tower and Signal share it): a note from the house in
 *    that chat, like the hologram's welcome back (app/api/hologram/welcome). She answers there with
 *    the conversation in front of her. Unless he is at that chat (open on a screen at home and used
 *    in the last 5 minutes), her answer also goes to his phone.
 *  - started anywhere else (a wake-up, a group room, a delegation): a self-followup due now, so the
 *    bridge wakes her the way her own wake-ups do. For a room she is told which one.
 * Not while she is in another turn: then it waits until that turn ends.
 *
 * One folder per job, data/background_jobs/<id>/:
 *   job.json        what to run, where, and who to wake (startJob)
 *   run.json        pids and start time (the runner)
 *   result.json     exit code, signal, timed out, stopped (the runner)
 *   stop.json       stop_background_job asked for it to end
 *   delivered.json  the wake was taken. Created exclusively: whoever creates it delivers, so the
 *                   runner's call (POST /api/background-jobs) and the watcher's sweep never both do.
 * The job's output goes to <project>/job_logs/<id>.log, in her workspace, so she can read it.
 */
import { spawn } from 'child_process';
import { randomBytes, randomUUID } from 'crypto';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { ownerAtConversation } from '@/lib/hologram-bus';
import { buildSandboxEnv } from '@/lib/sandbox-env';
import { atomicWriteJson, entryPath, type QueueEntry } from '@/lib/self-followup-store';
import { scrubKnownSecrets } from '@/lib/secret-guard';
import { turnsOpen } from '@/lib/turns-open';

export const MAX_RUNNING_PER_CHOOM = 3;
// A job may ask for up to three days (Donny, Dec 17: Genesis wanted to run something for days and come
// back with the result); one that does not say is still stopped at 12 hours, so a forgotten job can't
// run for three days by accident.
export const MAX_HOURS = 72;
export const DEFAULT_HOURS = 12;
const LOG_TAIL_LINES = 20;
const LOG_TAIL_BYTES = 8 * 1024;
const SWEEP_MS = 20_000;
const LOST_AFTER_MS = 2 * 60_000; // no run.json this long after starting: the runner never came up
const ENDED_SHOWN_MS = 24 * 3_600_000; // check_background_jobs lists jobs that ended in the last day
const KEPT_MS = 7 * 24 * 3_600_000; // a delivered job's folder is removed after a week (its log stays)
const ZONE = 'America/Denver';

export function jobsRoot(): string {
  return process.env.CHOOM_BACKGROUND_JOBS_DIR || path.resolve(process.cwd(), 'data', 'background_jobs');
}

/** Where the runner tells the app a job ended: the dev server itself, not the HTTPS front door. */
export function appUrl(): string {
  return process.env.CHOOM_APP_URL || `http://127.0.0.1:${process.env.PORT || 3000}`;
}

const RUNNER = path.resolve(process.cwd(), 'scripts', 'background-job-runner.mjs');

// ---- Types ---------------------------------------------------------------------------------

/** Who to wake when the job ends. */
export type JobOrigin =
  | { kind: 'chat'; chat_id: string }
  | { kind: 'wake'; room_id?: string; room_title?: string }
  | { kind: 'none' }; // the skill test page: there is nobody to wake

export interface JobSpec {
  id: string;
  choom_id: string;
  choom_name: string;
  label: string;
  command: string;
  shell_command: string;
  project_folder: string;
  cwd: string;
  log_path: string;
  log_rel: string;
  max_hours: number;
  max_ms: number;
  created_at: string;
  origin: JobOrigin;
  when_done?: string;
  notify_url: string;
  notify_retry_ms?: number;
}

interface RunInfo { runner_pid: number; pid: number; started_at: string }
interface ResultInfo {
  exit_code: number | null;
  signal: string | null;
  timed_out: boolean;
  stopped: boolean;
  ended_at: string;
  error?: string;
}
interface Delivered { taken_at: string; how: string; done_at?: string; phoned?: boolean; error?: string }

interface JobRecord {
  dir: string;
  spec: JobSpec;
  run?: RunInfo;
  result?: ResultInfo;
  stop?: { stopped_at: string };
  delivered?: Delivered;
}

export type JobState = 'starting' | 'running' | 'finished' | 'failed' | 'timed_out' | 'stopped' | 'lost';
const ENDED: ReadonlySet<JobState> = new Set(['finished', 'failed', 'timed_out', 'stopped', 'lost']);

export interface JobView {
  id: string;
  label: string;
  state: JobState;
  outcome: string;
  command: string;
  project_folder: string;
  log: string;
  started: string;
  ran_for: string;
  exit_code?: number | null;
  max_hours: number;
  when_done?: string;
  log_tail: string;
}

// ---- Reading jobs ----------------------------------------------------------------------------

function readJson<T>(file: string): T | undefined {
  try {
    return JSON.parse(fs.readFileSync(file, 'utf-8')) as T;
  } catch {
    return undefined;
  }
}

function readRecord(dir: string): JobRecord | null {
  const spec = readJson<JobSpec>(path.join(dir, 'job.json'));
  if (!spec) return null;
  return {
    dir,
    spec,
    run: readJson<RunInfo>(path.join(dir, 'run.json')),
    result: readJson<ResultInfo>(path.join(dir, 'result.json')),
    stop: readJson<{ stopped_at: string }>(path.join(dir, 'stop.json')),
    delivered: readJson<Delivered>(path.join(dir, 'delivered.json')),
  };
}

function isJobId(id: string): boolean {
  return /^bj_[0-9a-f]{8}$/.test(id);
}

function readJob(id: string): JobRecord | null {
  return isJobId(id) ? readRecord(path.join(jobsRoot(), id)) : null;
}

function allRecords(): JobRecord[] {
  const root = jobsRoot();
  if (!fs.existsSync(root)) return [];
  return fs.readdirSync(root)
    .filter(isJobId)
    .map((id) => readRecord(path.join(root, id)))
    .filter((r): r is JobRecord => r !== null);
}

function alive(pid: number | undefined): boolean {
  if (!pid) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch (e) {
    return (e as NodeJS.ErrnoException).code === 'EPERM';
  }
}

/** A runner from before the Mac last started can't be running, whatever its old pid is now. */
function startedBeforeBoot(run: RunInfo): boolean {
  const boot = Date.now() - os.uptime() * 1000;
  return Date.parse(run.started_at) < boot - 5_000;
}

export function stateOf(rec: JobRecord, now = Date.now()): JobState {
  const r = rec.result;
  if (r) {
    if (r.stopped) return 'stopped';
    if (r.timed_out) return 'timed_out';
    return r.exit_code === 0 ? 'finished' : 'failed';
  }
  if (rec.run) return alive(rec.run.runner_pid) && !startedBeforeBoot(rec.run) ? 'running' : 'lost';
  return now - Date.parse(rec.spec.created_at) > LOST_AFTER_MS ? 'lost' : 'starting';
}

export function fmtDuration(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return `${s} second${s === 1 ? '' : 's'}`;
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  return m % 60 ? `${h} h ${m % 60} min` : `${h} h`;
}

function fmtWhen(iso: string): string {
  return new Date(iso).toLocaleString('en-US', {
    weekday: 'short', hour: 'numeric', minute: '2-digit', timeZone: ZONE,
  });
}

function startedAt(rec: JobRecord): string {
  return rec.run?.started_at || rec.spec.created_at;
}

function ranFor(rec: JobRecord, now: number): number {
  const end = rec.result ? Date.parse(rec.result.ended_at) : now;
  return end - Date.parse(startedAt(rec));
}

/** What happened, in words: "finished (exit code 0) after 12 min". */
function outcomeOf(rec: JobRecord, state: JobState, now: number): string {
  const after = fmtDuration(ranFor(rec, now));
  const r = rec.result;
  switch (state) {
    case 'starting': return 'is starting';
    case 'running': return `is running (${after} so far)`;
    case 'finished': return `finished (exit code 0) after ${after}`;
    case 'failed':
      if (r?.error) return `could not run: ${r.error}`;
      return r?.signal
        ? `was ended by ${r.signal} after ${after}`
        : `failed (exit code ${r?.exit_code}) after ${after}`;
    case 'timed_out': return `was stopped at its time limit (${fmtDuration(rec.spec.max_ms)})`;
    case 'stopped': return `was stopped by you after ${after}`;
    case 'lost': return 'stopped without reporting back (the Mac or its runner may have restarted while it ran)';
  }
}

/** The last lines of the log, as a terminal would have left them (progress bars redraw with \r). */
export function logTail(file: string, lines = LOG_TAIL_LINES): string {
  let text = '';
  try {
    const fd = fs.openSync(file, 'r');
    try {
      const size = fs.fstatSync(fd).size;
      const len = Math.min(size, LOG_TAIL_BYTES);
      const buf = Buffer.alloc(len);
      fs.readSync(fd, buf, 0, len, size - len);
      text = buf.toString('utf-8');
      if (size > len) text = text.slice(text.indexOf('\n') + 1); // drop a partial first line
    } finally {
      fs.closeSync(fd);
    }
  } catch {
    return '';
  }
  // eslint-disable-next-line no-control-regex
  const clean = text.replace(/\x1b\[[0-9;?]*[A-Za-z]/g, '');
  const shown = clean.split('\n').map((l) => {
    const parts = l.split('\r').filter((p) => p.trim() !== '');
    return parts.length ? parts[parts.length - 1] : '';
  });
  while (shown.length && shown[shown.length - 1].trim() === '') shown.pop();
  return scrubKnownSecrets(shown.slice(-lines).join('\n'));
}

export function viewOf(rec: JobRecord, now = Date.now()): JobView {
  const state = stateOf(rec, now);
  return {
    id: rec.spec.id,
    label: rec.spec.label,
    state,
    outcome: outcomeOf(rec, state, now),
    command: rec.spec.command,
    project_folder: rec.spec.project_folder,
    log: rec.spec.log_rel,
    started: fmtWhen(startedAt(rec)),
    ran_for: fmtDuration(ranFor(rec, now)),
    ...(rec.result ? { exit_code: rec.result.exit_code } : {}),
    max_hours: rec.spec.max_hours,
    ...(rec.spec.when_done ? { when_done: rec.spec.when_done } : {}),
    log_tail: logTail(rec.spec.log_path),
  };
}

/** Her jobs, newest first: the running ones and those that ended in the last day (or the one asked for). */
export function listJobs(choomId: string, opts: { id?: string; now?: number } = {}): JobView[] {
  const now = opts.now ?? Date.now();
  return allRecords()
    .filter((r) => r.spec.choom_id === choomId)
    .filter((r) => (opts.id ? r.spec.id === opts.id : !r.result || now - Date.parse(r.result.ended_at) < ENDED_SHOWN_MS))
    .sort((a, b) => Date.parse(startedAt(b)) - Date.parse(startedAt(a)))
    .map((r) => viewOf(r, now));
}

/** Every job on the machine, for GET /api/background-jobs. */
export function listAllJobs(now = Date.now()): Array<JobView & { choom: string; delivered?: Delivered }> {
  return allRecords()
    .sort((a, b) => Date.parse(startedAt(b)) - Date.parse(startedAt(a)))
    .map((r) => ({ ...viewOf(r, now), choom: r.spec.choom_name, ...(r.delivered ? { delivered: r.delivered } : {}) }));
}

// ---- Starting and stopping -------------------------------------------------------------------

/**
 * Habits from run_command that would end the job at once: `nohup` in front and `&` at the end.
 * The job is in the background already; with a trailing & the runner would see the shell end
 * straight away and wake her for a job still going.
 */
export function cleanJobCommand(command: string): { command: string; note?: string } {
  let c = command.trim();
  const notes: string[] = [];
  if (/^nohup\s+/.test(c)) {
    c = c.replace(/^nohup\s+/, '');
    notes.push('nohup');
  }
  if (/(^|[^&])&\s*$/.test(c)) {
    c = c.replace(/\s*&\s*$/, '');
    notes.push('the & at the end');
  }
  return notes.length
    ? { command: c, note: `Left out ${notes.join(' and ')}: the job runs in the background already, and you are woken when the command itself ends.` }
    : { command: c };
}

export interface StartInput {
  choomId: string;
  choomName: string;
  projectFolder: string;
  projectDir: string;
  /** As she wrote it (after cleanJobCommand). */
  command: string;
  /** What bash runs: the command with the project's venv activated (CodeSandbox.prepareCommand). */
  shellCommand: string;
  label?: string;
  whenDone?: string;
  maxHours?: number;
  origin: JobOrigin;
}

export type StartResult =
  | { ok: true; job: JobView; message: string; pid?: number }
  | { ok: false; error: string };

export async function startJob(input: StartInput, opts: { waitMs?: number; notifyRetryMs?: number } = {}): Promise<StartResult> {
  const running = listJobs(input.choomId).filter((j) => j.state === 'running' || j.state === 'starting');
  if (running.length >= MAX_RUNNING_PER_CHOOM) {
    return {
      ok: false,
      error: `You already have ${running.length} background jobs running (${running.map((j) => `${j.id} "${j.label}"`).join(', ')}); ${MAX_RUNNING_PER_CHOOM} is the most at once. Wait for one to end (you'll be woken) or stop one with stop_background_job.`,
    };
  }

  const id = `bj_${randomBytes(4).toString('hex')}`;
  const dir = path.join(jobsRoot(), id);
  const hours = Math.min(MAX_HOURS, Math.max(1 / 3600, Number(input.maxHours) || DEFAULT_HOURS));
  const logRel = path.join(input.projectFolder, 'job_logs', `${id}.log`);
  const spec: JobSpec = {
    id,
    choom_id: input.choomId,
    choom_name: input.choomName,
    label: (input.label || input.command).trim().slice(0, 80),
    command: input.command,
    shell_command: input.shellCommand,
    project_folder: input.projectFolder,
    cwd: input.projectDir,
    log_path: path.join(input.projectDir, 'job_logs', `${id}.log`),
    log_rel: logRel,
    max_hours: Math.round(hours * 1000) / 1000,
    max_ms: Math.round(hours * 3_600_000),
    created_at: new Date().toISOString(),
    origin: input.origin,
    ...(input.whenDone?.trim() ? { when_done: input.whenDone.trim().slice(0, 600) } : {}),
    notify_url: `${appUrl()}/api/background-jobs`,
    ...(opts.notifyRetryMs ? { notify_retry_ms: opts.notifyRetryMs } : {}),
  };
  fs.mkdirSync(path.dirname(spec.log_path), { recursive: true });
  atomicWriteJson(path.join(dir, 'job.json'), spec);

  try {
    await new Promise<void>((resolve, reject) => {
      const p = spawn(process.execPath, [RUNNER, 'launch', dir], {
        cwd: input.projectDir,
        // C-48: deny-by-default env, as for run_command. The job never holds the app's keys.
        env: buildSandboxEnv({ PYTHONDONTWRITEBYTECODE: '1' }),
        detached: true,
        stdio: 'ignore',
      });
      p.on('error', reject);
      p.on('exit', () => resolve());
    });
  } catch (e) {
    fs.rmSync(dir, { recursive: true, force: true });
    return { ok: false, error: `Could not start the job: ${e instanceof Error ? e.message : String(e)}` };
  }

  // A moment for the command to start, or to fail at once ("command not found"): then she hears it now.
  const until = Date.now() + (opts.waitMs ?? 3_000);
  let rec = readRecord(dir);
  while (rec && !rec.run && !rec.result && Date.now() < until) {
    await new Promise((r) => setTimeout(r, 100));
    rec = readRecord(dir);
  }
  if (rec?.run && !rec.result) {
    await new Promise((r) => setTimeout(r, Math.min(1_000, opts.waitMs ?? 1_000)));
    rec = readRecord(dir);
  }
  if (!rec) return { ok: false, error: 'The job vanished as it started.' };

  const job = viewOf(rec);
  if (rec.result) {
    claim(rec, 'she saw it end when she started it');
    return { ok: true, job, message: `Job ${id} ${job.outcome}. It ended before this call returned, so there will be no wake-up for it.` };
  }
  return {
    ok: true,
    job,
    pid: rec.run?.pid,
    message: `Started ${id} ("${spec.label}") in ${input.projectFolder}. Its output goes to ${logRel}. `
      + `You'll be woken when it ends${input.origin.kind === 'chat' ? ', here in this chat' : ''}, with its exit code and the end of its log: `
      + `don't wait for it or check on it in a loop. It is stopped if it runs longer than ${fmtDuration(spec.max_ms)}.`,
  };
}

export function stopJob(choomId: string, id: string): { ok: boolean; message: string } {
  const rec = readJob(id);
  if (!rec || rec.spec.choom_id !== choomId) {
    const mine = listJobs(choomId).map((j) => `${j.id} "${j.label}" (${j.state})`);
    return { ok: false, message: `No job ${id} of yours. Your jobs: ${mine.join(', ') || 'none'}.` };
  }
  const state = stateOf(rec);
  if (state !== 'running' && state !== 'starting') {
    return { ok: false, message: `${id} isn't running: it ${outcomeOf(rec, state, Date.now())}.` };
  }
  atomicWriteJson(path.join(rec.dir, 'stop.json'), { stopped_at: new Date().toISOString() });
  claim(rec, 'she stopped it');
  const pid = rec.run?.pid;
  if (pid) {
    try { process.kill(-pid, 'SIGTERM'); } catch { /* already ended */ }
    setTimeout(() => { try { process.kill(-pid, 'SIGKILL'); } catch { /* ended */ } }, 10_000).unref();
  }
  return { ok: true, message: `Stopping ${id} ("${rec.spec.label}") and everything it started. There will be no wake-up for it. Its log: ${rec.spec.log_rel}.` };
}

// ---- Waking her ------------------------------------------------------------------------------

/** Takes the job's wake. False when someone already did. */
function claim(rec: JobRecord, how: string): boolean {
  try {
    fs.writeFileSync(path.join(rec.dir, 'delivered.json'), JSON.stringify({ taken_at: new Date().toISOString(), how }, null, 2), { flag: 'wx' });
    return true;
  } catch {
    return false;
  }
}

function noteDelivered(rec: JobRecord, extra: Partial<Delivered>): void {
  const file = path.join(rec.dir, 'delivered.json');
  const now = readJson<Delivered>(file) || { taken_at: new Date().toISOString(), how: '' };
  try { atomicWriteJson(file, { ...now, ...extra }); } catch { /* the wake went out; the record is a nicety */ }
}

function jobFacts(view: JobView): string {
  return [
    `Command: ${view.command}`,
    `Folder: ${view.project_folder}`,
    `Log: ${view.log}${view.log_tail ? ', last lines:' : ' (nothing in it; if your command wrote its own log file, look there)'}`,
    ...(view.log_tail ? ['```', view.log_tail, '```'] : []),
    ...(view.when_done ? [`What you wanted to do when it ended: ${view.when_done}`] : []),
  ].join('\n');
}

/** The note in her chat with Donny (role system: the chat window doesn't show it). */
export function chatNoteText(view: JobView, open: boolean): string {
  return `[Note from the house, not from Donny: your background job ${view.id} ("${view.label}") ${view.outcome}.\n`
    + `${jobFacts(view)}\n`
    + 'Look at whatever you need (the log, the files it made), then tell Donny how it went, in a few words. '
    + (open
      ? 'He is at this chat right now.'
      : "He isn't at this chat right now, so your answer also goes to his phone.")
    + ' No need to mention this note.]';
}

/** The self-followup for a job started in a wake-up, a room or a delegation. */
export function wakePromptText(spec: JobSpec, view: JobView, extra?: string): string {
  const where = spec.origin.kind === 'wake' && spec.origin.room_id
    ? `in the room "${spec.origin.room_title || spec.origin.room_id}"`
    : 'during a wake-up or a task, not in your chat with Donny';
  const tell = spec.origin.kind === 'wake' && spec.origin.room_id
    ? `If the room should hear, tell them with talk_with_sisters in "${spec.origin.room_title || spec.origin.room_id}"; if Donny needs to know, your reply reaches him.`
    : 'If Donny needs to know, your reply reaches him.';
  return `Your background job ${view.id} ("${view.label}") ${view.outcome}. You started it ${where}.\n`
    + `${jobFacts(view)}\n`
    + `${extra ? `${extra}\n` : ''}`
    + `Look at whatever you need, then decide who should hear. ${tell} If nobody needs to hear about it, end quietly.`;
}

function wakeEntry(spec: JobSpec, prompt: string): QueueEntry {
  const now = new Date().toISOString();
  return {
    id: `sf_${randomUUID().slice(0, 8)}`,
    choom_id: spec.choom_id,
    choom_name: spec.choom_name,
    prompt,
    reason: `background job ${spec.id} ended`,
    trigger_at: now,
    created_at: now,
    written_at: now,
    consumed: false,
    status: 'pending',
    from: 'background_job',
  };
}

export interface WakeDeps {
  /** She is in another turn right now (web, Signal, heartbeat, room…). */
  choomBusy(choomName: string): boolean;
  /** Someone is at this chat: a browser at home (or the travel glass) has it open and was used lately. */
  chatOpen(chatId: string): boolean;
  /** Sends the note to her chat and returns her answer. */
  chatNote(args: { choomId: string; chatId: string; note: string }): Promise<string>;
  /** Her answer to Donny's phone (Signal, through the bridge's notification queue). */
  toPhone(args: { choomId: string; text: string }): Promise<void>;
  /** A self-followup due now (the bridge fires it within a minute). */
  queueWake(entry: QueueEntry): void;
}

export function defaultWakeDeps(): WakeDeps {
  return {
    choomBusy: (name) => turnsOpen().some((t) => t.who === name),
    chatOpen: (chatId) => ownerAtConversation('chat', chatId),
    async chatNote({ choomId, chatId, note }) {
      const { UNPROMPTED_MAX_ITERATIONS } = await import('@/lib/chat-shared');
      const base = appUrl();
      const settingsRes = await fetch(`${base}/api/settings/defaults`, { cache: 'no-store' });
      const settings = await settingsRes.json();
      const res = await fetch(`${base}/api/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          choomId, chatId, message: note, note: true, settings,
          // Her answer goes to his phone from here when he isn't looking; she doesn't send her own too.
          suppressNotifications: true,
          // A turn nobody asked for, held to the same rounds as her wake-ups.
          maxIterationsOverride: UNPROMPTED_MAX_ITERATIONS,
        }),
      });
      if (!res.ok || !res.body) throw new Error(`chat answered ${res.status}`);
      return readReply(res.body);
    },
    async toPhone({ choomId, text }) {
      const { default: prisma } = await import('@/lib/db');
      await prisma.notification.create({ data: { choomId, message: text, includeAudio: true } });
    },
    queueWake(entry) {
      atomicWriteJson(entryPath(entry.choom_id, 'pending', entry.id), entry);
    },
  };
}

/** Her answer from /api/chat's stream: the done event's copy (cleaned up) over the streamed text. */
export async function readReply(body: ReadableStream<Uint8Array>): Promise<string> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffered = '';
  let streamed = '';
  let done: string | null = null;
  let error: string | null = null;
  // Read to the end, never cancel: Next tees server-side fetch bodies, and cancelling one branch
  // waits forever for the other (the gate camera hang, 2026-11-29).
  for (;;) {
    const { value, done: ended } = await reader.read();
    if (ended) break;
    buffered += decoder.decode(value, { stream: true });
    let nl: number;
    while ((nl = buffered.indexOf('\n')) >= 0) {
      const line = buffered.slice(0, nl).trim();
      buffered = buffered.slice(nl + 1);
      if (!line.startsWith('data: ')) continue;
      let ev: { type?: string; content?: string; length?: number; error?: string };
      try { ev = JSON.parse(line.slice(6)); } catch { continue; }
      if (ev.type === 'content') streamed += ev.content || '';
      else if (ev.type === 'retract_partial') streamed = streamed.slice(0, Math.max(0, streamed.length - (Number(ev.length) || 0)));
      else if (ev.type === 'done' && done === null) done = ev.content || '';
      else if (ev.type === 'error') error = ev.error || 'unknown error';
    }
  }
  if (done) return done;
  if (error && !streamed.trim()) throw new Error(error);
  return streamed;
}

export interface Delivery { taken: boolean; why: string; finished?: Promise<void> }

/**
 * Wakes her for a job that ended, unless someone already did. `taken: false` means ask again later
 * (still running, or she is in another turn); the runner keeps asking until it is taken.
 */
export function deliverJob(id: string, deps: WakeDeps = defaultWakeDeps(), now = Date.now()): Delivery {
  const rec = readJob(id);
  if (!rec) return { taken: true, why: 'no such job' };
  if (rec.delivered) return { taken: true, why: 'already taken' };
  const state = stateOf(rec, now);
  if (!ENDED.has(state)) return { taken: false, why: 'still running' };
  if (state === 'stopped' || rec.spec.origin.kind === 'none') {
    claim(rec, state === 'stopped' ? 'she stopped it' : 'nobody to wake');
    return { taken: true, why: 'nobody to wake' };
  }
  if (deps.choomBusy(rec.spec.choom_name)) return { taken: false, why: `${rec.spec.choom_name} is in another turn` };

  const origin = rec.spec.origin;
  if (origin.kind === 'chat') {
    if (!claim(rec, 'note in her chat')) return { taken: true, why: 'already taken' };
    const open = deps.chatOpen(origin.chat_id);
    const view = viewOf(rec, now);
    console.log(`   ⏹️  Background job ${id} (${rec.spec.choom_name}) ${view.outcome}: note to her chat${open ? '' : ' (and his phone)'}`);
    const finished = (async () => {
      try {
        const answer = (await deps.chatNote({ choomId: rec.spec.choom_id, chatId: origin.chat_id, note: chatNoteText(view, open) })).trim();
        const phone = !open && answer !== '' && !/^\(quiet\)$/i.test(answer);
        if (phone) await deps.toPhone({ choomId: rec.spec.choom_id, text: answer });
        noteDelivered(rec, { done_at: new Date().toISOString(), phoned: phone });
      } catch (e) {
        // The chat turn didn't happen: wake her the other way, so the end of the job still reaches her.
        const why = e instanceof Error ? e.message : String(e);
        console.warn(`   ⚠️  Background job ${id}: the note to her chat failed (${why}); queued a wake-up instead`);
        deps.queueWake(wakeEntry(rec.spec, wakePromptText(rec.spec, view, `(It was meant for your chat with Donny, but that turn failed: ${why}.)`)));
        noteDelivered(rec, { error: why, how: 'wake-up (the chat note failed)' });
      }
    })();
    return { taken: true, why: 'note in her chat', finished };
  }

  if (!claim(rec, 'wake-up')) return { taken: true, why: 'already taken' };
  const view = viewOf(rec, now);
  console.log(`   ⏹️  Background job ${id} (${rec.spec.choom_name}) ${view.outcome}: wake-up queued`);
  deps.queueWake(wakeEntry(rec.spec, wakePromptText(rec.spec, view)));
  return { taken: true, why: 'wake-up queued' };
}

/** Delivers every ended job not yet taken, and clears out week-old ones. */
export function sweepJobs(deps: WakeDeps = defaultWakeDeps(), now = Date.now()): Delivery[] {
  const out: Delivery[] = [];
  for (const rec of allRecords()) {
    if (rec.delivered) {
      if (now - Date.parse(rec.delivered.taken_at) > KEPT_MS) fs.rmSync(rec.dir, { recursive: true, force: true });
      continue;
    }
    if (!ENDED.has(stateOf(rec, now))) continue;
    try {
      out.push(deliverJob(rec.spec.id, deps, now));
    } catch (e) {
      console.warn(`   ⚠️  Background job ${rec.spec.id}: ${e instanceof Error ? e.message : String(e)}`);
    }
  }
  return out;
}

/**
 * The runner tells the app when a job ends; this sweep catches the rest (a job whose runner died,
 * a wake that had to wait for her turn to end, the app restarting at the wrong moment). Kept on
 * globalThis so a hot reload doesn't start a second one; the sweep itself is looked up there each
 * time, so a reload's new code is what runs.
 */
export function ensureJobWatcher(): void {
  const g = globalThis as unknown as { __choomJobWatcher?: ReturnType<typeof setInterval>; __choomJobSweep?: () => void };
  g.__choomJobSweep = () => { sweepJobs(); };
  if (g.__choomJobWatcher || process.env.JEST_WORKER_ID) return;
  g.__choomJobWatcher = setInterval(() => {
    try { g.__choomJobSweep?.(); } catch (e) { console.warn('Background job sweep failed:', e); }
  }, SWEEP_MS);
  g.__choomJobWatcher.unref?.();
}
