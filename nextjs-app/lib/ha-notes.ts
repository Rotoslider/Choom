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
 *
 * Where she wakes (Donny, 2026-12-17: "show it in the browser chat when im at the desk"): if he has one of
 * her chats open at home and used it in the last few minutes, the note goes into that chat and her answer
 * shows there (waiting while she is in another turn); otherwise it is a wake-up the bridge fires, and she
 * answers on Signal.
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
  /** One of her chats Donny has open at the desk and used lately, or null. */
  atHerChat?(choomId: string): Promise<string | null>;
  /** She is in another turn right now. */
  choomBusy?(choomName: string): boolean;
  /** A note into that chat; returns her answer. */
  chatNote?(args: { choomId: string; chatId: string; note: string }): Promise<string>;
  /** While she is busy: how often to look again, and for how long at most (then a wake-up instead). */
  retryMs?: number;
  maxWaitMs?: number;
}

export interface NoteResult {
  delivered: string[];
  woke: string[];
  held: string[];
  skipped?: string;
  /** Who was woken in the chat Donny has open (the rest by a wake-up the bridge fires). */
  inChat?: string[];
  /** Settles when the chat notes are done (tests wait on it). */
  finished?: Promise<void>;
}

const CHAT_LINE = '[From the house: a Home Assistant automation just left a note in your inbox. This is a reading '
  + 'from the house, not a note of yours and not a request from Donny. He is at his desk with this chat open, so '
  + 'answer here.]';
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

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
  const chatNotes: Promise<void>[] = [];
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
    const prompt = `Home Assistant left a note in your inbox${from ? ` from the automation "${from}"` : ''}: "${title ? `${title}: ` : ''}${text}". `
      + 'It is a reading from the house, not a request from Donny. Read it (check_inbox), decide whether it matters, '
      + 'and tell Donny only if he needs to know.';
    const wakeEntry = {
      id: `sf_${randomUUID().slice(0, 8)}`,
      choom_id: c.id,
      choom_name: c.name,
      prompt,
      reason: `Home Assistant note${from ? ` (${from})` : ''}`,
      trigger_at: iso,
      created_at: iso,
      written_at: iso,
      consumed: false,
      status: 'pending',
      from: 'ha_note',
    } as QueueEntry;
    const chatId = deps.atHerChat && deps.chatNote ? await deps.atHerChat(c.id).catch(() => null) : null;
    if (chatId) {
      (out.inChat ??= []).push(c.name);
      chatNotes.push((async () => {
        const retry = deps.retryMs ?? 15_000;
        const until = Date.now() + (deps.maxWaitMs ?? 10 * 60_000);
        while (deps.choomBusy?.(c.name) && Date.now() < until) await sleep(retry);
        if (deps.choomBusy?.(c.name)) { deps.queueWake(wakeEntry); return; }
        try {
          await deps.chatNote!({ choomId: c.id, chatId, note: `${CHAT_LINE}\n\n${prompt}` });
        } catch (e) {
          console.warn(`🏠 Home Assistant note: the note to ${c.name}'s chat failed (${(e as Error).message}); queued a wake-up instead`);
          deps.queueWake(wakeEntry);
        }
      })());
    } else {
      deps.queueWake(wakeEntry);
    }
    state.last_wake[c.id] = iso;
    out.woke.push(c.name);
  }
  if (chatNotes.length) out.finished = Promise.all(chatNotes).then(() => undefined);
  if (out.woke.length) {
    fs.mkdirSync(path.dirname(deps.statePath), { recursive: true });
    fs.writeFileSync(deps.statePath, JSON.stringify(state, null, 2));
  }
  return out;
}
