/**
 * Notes Home Assistant automations leave the Chooms (2026-12-17).
 *
 * An automation (one a Choom proposed and Donny turned on, or one of his own) ends with
 *   - event: choom_note
 *     event_data: { to: "genesis" | "genesis, aloy" | "all", text: "...", wake: true, title: "..." }
 * The app's listener (lib/ha-event-listener.ts) hears it, and the note goes into each one's inbox as a
 * dated letter from Home Assistant (check_inbox reads it, as sister mail). wake: true also wakes her, at
 * most once every WAKE_COOLDOWN_MS each, so a flapping sensor can't burn her turns; the notes are written
 * either way. The Chooms can't fire choom_note themselves (ha_fire_event refuses it: they have
 * leave_for_sister), so every note comes from the house.
 */
import { randomUUID } from 'crypto';
import * as fs from 'fs';
import * as path from 'path';
import { ensureCommonsLayout, inboxPath, letterFileName, letterText } from '@/lib/commons';
import type { QueueEntry } from '@/lib/self-followup-store';

export const NOTE_EVENT = 'choom_note';
export const WAKE_COOLDOWN_MS = 15 * 60_000;
const MAX_TEXT = 1500;

export interface NoteDeps {
  chooms(): Promise<Array<{ id: string; name: string }>>;
  root: string;
  queueWake(entry: QueueEntry): void;
  statePath: string;
  now?: () => Date;
}

export interface NoteResult { delivered: string[]; woke: string[]; held: string[]; skipped?: string }

function clean(x: unknown, max: number): string {
  // eslint-disable-next-line no-control-regex
  return typeof x === 'string' ? x.replace(/[\u0000-\u0008\u000b-\u001f\u007f]/g, '').trim().slice(0, max) : '';
}

function readState(file: string): { last_wake: Record<string, string> } {
  try { return JSON.parse(fs.readFileSync(file, 'utf-8')); } catch { return { last_wake: {} }; }
}

export async function deliverHaNote(data: unknown, deps: NoteDeps): Promise<NoteResult> {
  const d = (data && typeof data === 'object' ? data : {}) as Record<string, unknown>;
  const text = clean(d.text ?? d.message, MAX_TEXT);
  if (!text) return { delivered: [], woke: [], held: [], skipped: 'no text' };
  const title = clean(d.title, 80) || undefined;
  const from = clean(d.from, 80);
  const wake = d.wake === true || d.wake === 'true';
  const all = await deps.chooms();
  const asked = (Array.isArray(d.to) ? d.to : String(d.to ?? '').split(/[,;\s]+/))
    .map((x) => String(x).trim().toLowerCase()).filter(Boolean);
  const to = asked.includes('all') || asked.includes('everyone') ? all : all.filter((c) => asked.includes(c.name.toLowerCase()));
  if (!to.length) return { delivered: [], woke: [], held: [], skipped: `nobody named: to=${JSON.stringify(d.to ?? '')}` };

  const now = (deps.now || (() => new Date()))();
  ensureCommonsLayout(all.map((c) => c.name), deps.root);
  const sender = `Home Assistant${from ? ` (${from})` : ''}`;
  const body = `${text}\n\n— left by a Home Assistant automation${from ? ` ("${from}")` : ''}: a reading from the house, not a message from Donny.`;
  const state = readState(deps.statePath);
  const out: NoteResult = { delivered: [], woke: [], held: [] };
  for (const c of to) {
    const dir = path.join(deps.root, inboxPath(c.name));
    fs.mkdirSync(dir, { recursive: true });
    let name = letterFileName(title || text.slice(0, 60), 'home_assistant', now);
    if (fs.existsSync(path.join(dir, name))) name = name.replace(/\.md$/, `_${randomUUID().slice(0, 4)}.md`);
    fs.writeFileSync(path.join(dir, name), letterText(sender, c.name, title, body, [], now));
    out.delivered.push(c.name);
    if (!wake) continue;
    const last = Date.parse(state.last_wake[c.id] || '') || 0;
    if (now.getTime() - last < WAKE_COOLDOWN_MS) { out.held.push(c.name); continue; }
    const iso = now.toISOString();
    deps.queueWake({
      id: `sf_${randomUUID().slice(0, 8)}`,
      choom_id: c.id,
      choom_name: c.name,
      prompt: `Home Assistant left a note in your inbox${from ? ` from the automation "${from}"` : ''}: "${title ? `${title}: ` : ''}${text}". `
        + 'It is a reading from the house, not a request from Donny. Read it (check_inbox), decide whether it matters, '
        + 'and tell Donny only if he needs to know.',
      reason: `Home Assistant note${from ? ` (${from})` : ''}`,
      trigger_at: iso,
      created_at: iso,
      written_at: iso,
      consumed: false,
      status: 'pending',
      from: 'ha_note',
    } as QueueEntry);
    state.last_wake[c.id] = iso;
    out.woke.push(c.name);
  }
  if (out.woke.length) {
    fs.mkdirSync(path.dirname(deps.statePath), { recursive: true });
    fs.writeFileSync(deps.statePath, JSON.stringify(state, null, 2));
  }
  return out;
}
