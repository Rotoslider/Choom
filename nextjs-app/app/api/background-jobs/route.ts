/**
 * The Chooms' background jobs (lib/background-jobs.ts).
 *
 * GET  /api/background-jobs           every job on this machine, newest first: who, what, state,
 *                                     the end of its log and how its wake went (for Donny or me)
 * POST /api/background-jobs { id }    the job's runner (scripts/background-job-runner.mjs), once
 *                                     the command has ended: wakes the Choom unless that's done.
 *                                     { taken: false } means ask again later (she's in another turn).
 *
 * Both only from home: the runner calls from this machine, and a job's command and log are his.
 */
import { NextResponse } from 'next/server';
import { deliverJob, ensureJobWatcher, listAllJobs } from '@/lib/background-jobs';
import { requestFromAway } from '@/lib/hologram-bus';

export const dynamic = 'force-dynamic';

export async function GET(request: Request) {
  if (requestFromAway(request)) return NextResponse.json({ error: 'only from home' }, { status: 403 });
  ensureJobWatcher();
  return NextResponse.json({ jobs: listAllJobs() });
}

export async function POST(request: Request) {
  if (requestFromAway(request)) return NextResponse.json({ error: 'only from home' }, { status: 403 });
  ensureJobWatcher();
  const body = (await request.json().catch(() => ({}))) as { id?: unknown };
  const id = typeof body.id === 'string' ? body.id : '';
  if (!id) return NextResponse.json({ error: 'id is required' }, { status: 400 });
  const { taken, why } = deliverJob(id);
  return NextResponse.json({ taken, why });
}
