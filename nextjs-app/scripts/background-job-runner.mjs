#!/usr/bin/env node
/**
 * Runs one Choom background job (start_background_job, lib/background-jobs.ts), apart from the app.
 *
 *   node background-job-runner.mjs launch <jobDir>   started by the app: starts "run" and exits at once
 *   node background-job-runner.mjs run <jobDir>      runs the job's command, waits, reports
 *
 * Two steps so the runner is nobody's child: "launch" exits right away, the "run" process is
 * re-parented to launchd, and it is in a session of its own. A restart of the app (Donny's, or
 * the Sunday 1:30 one) kills the app's own process tree and group; the job is in neither, so it
 * keeps going.
 *
 * <jobDir> holds the job's files (see lib/background-jobs.ts):
 *   job.json     what to run (the app wrote it)
 *   run.json     written here once the command is running: pids, start time
 *   result.json  written here when it ends: exit code, signal, timed out, stopped
 * The command runs in its own process group, so stopping a job (or its time limit) ends
 * everything it started. Its output goes to job.log_path.
 *
 * When the command ends, this tells the app (POST job.notify_url { id }), which wakes the Choom.
 * Until the app answers that it took the job, it asks again every 30 s for up to 6 hours: the app
 * may be restarting, or the Choom busy with another turn.
 */
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const [, , mode, jobDir] = process.argv;

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, 'utf-8'));
}

function writeJson(file, obj) {
  const tmp = `${file}.tmp.${process.pid}`;
  fs.writeFileSync(tmp, JSON.stringify(obj, null, 2));
  fs.renameSync(tmp, file);
}

if (!jobDir || (mode !== 'launch' && mode !== 'run')) {
  console.error('usage: background-job-runner.mjs launch|run <jobDir>');
  process.exit(2);
}

if (mode === 'launch') {
  const child = spawn(process.execPath, [fileURLToPath(import.meta.url), 'run', jobDir], {
    detached: true,
    stdio: 'ignore',
    env: process.env,
  });
  child.unref();
  process.exit(0);
}

// ---- run -------------------------------------------------------------------------------------
const job = readJson(path.join(jobDir, 'job.json'));
const runFile = path.join(jobDir, 'run.json');
const resultFile = path.join(jobDir, 'result.json');
const stopFile = path.join(jobDir, 'stop.json');

let finished = false;
function finish(result) {
  if (finished) return;
  finished = true;
  try {
    writeJson(resultFile, { ...result, stopped: fs.existsSync(stopFile), ended_at: new Date().toISOString() });
  } catch (e) {
    console.error(`could not write ${resultFile}: ${e}`);
  }
  void tellTheApp();
}

let logFd;
try {
  fs.mkdirSync(path.dirname(job.log_path), { recursive: true });
  logFd = fs.openSync(job.log_path, 'a');
} catch (e) {
  finish({ exit_code: null, signal: null, timed_out: false, error: `could not open the log ${job.log_path}: ${e.message}` });
}

if (logFd !== undefined) {
  const child = spawn('/bin/bash', ['-c', job.shell_command], {
    cwd: job.cwd,
    stdio: ['ignore', logFd, logFd],
    detached: true, // its own process group: kill(-pid) ends everything it started
    env: process.env,
  });
  let timedOut = false;
  const killGroup = (signal) => {
    try { process.kill(-child.pid, signal); } catch { /* already gone */ }
  };
  const limit = setTimeout(() => {
    timedOut = true;
    killGroup('SIGTERM');
    setTimeout(() => killGroup('SIGKILL'), 15_000).unref();
  }, Math.max(1_000, Number(job.max_ms) || 12 * 3_600_000));

  child.on('error', (e) => {
    clearTimeout(limit);
    finish({ exit_code: null, signal: null, timed_out: false, error: `could not start bash: ${e.message}` });
  });
  child.on('spawn', () => {
    try {
      writeJson(runFile, { runner_pid: process.pid, pid: child.pid, started_at: new Date().toISOString() });
    } catch (e) {
      console.error(`could not write ${runFile}: ${e}`);
    }
  });
  child.on('exit', (code, signal) => {
    clearTimeout(limit);
    try { fs.closeSync(logFd); } catch { /* closed */ }
    finish({ exit_code: code, signal, timed_out: timedOut });
  });
}

async function tellTheApp() {
  const url = job.notify_url;
  if (!url) return;
  const until = Date.now() + 6 * 3_600_000;
  while (Date.now() < until) {
    try {
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: job.id }),
        signal: AbortSignal.timeout(15_000),
      });
      const answer = await res.json().catch(() => ({}));
      if (res.ok && answer.taken) return;
    } catch {
      /* the app is down or restarting: ask again */
    }
    await new Promise((r) => setTimeout(r, Number(job.notify_retry_ms) || 30_000));
  }
}
