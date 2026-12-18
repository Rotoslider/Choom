/**
 * The app's ear on Home Assistant (2026-12-17): one websocket, subscribed to choom_note events, each handed
 * to deliverHaNote (lib/ha-notes.ts). Started by instrumentation.ts when the server starts; kept on
 * globalThis so a hot reload doesn't open a second one. Reconnects on its own (5 s, doubling to 5 min) and
 * pings every 50 s so a silently dropped connection is noticed. Never throws into the app.
 */
import { NOTE_EVENT, deliverHaNote, type NoteDeps } from '@/lib/ha-notes';

const PING_MS = 50_000;
const PONG_WAIT_MS = 20_000;
const BACKOFF_MIN_MS = 5_000;
const BACKOFF_MAX_MS = 5 * 60_000;

interface ListenerState { started: boolean; backoff: number; connectedAt?: string; lastEventAt?: string; lastError?: string }

export function listenerStatus(): ListenerState | null {
  return (globalThis as unknown as { __choomHaListener?: ListenerState }).__choomHaListener ?? null;
}

async function haSettings(): Promise<{ baseUrl: string; accessToken: string } | null> {
  const { loadConfig } = await import('@/lib/bridge-config-store');
  const ha = ((await loadConfig()) as Record<string, unknown>)?.homeAssistant as { baseUrl?: string; accessToken?: string } | undefined;
  return ha?.baseUrl && ha?.accessToken ? { baseUrl: ha.baseUrl, accessToken: ha.accessToken } : null;
}

export async function defaultNoteDeps(): Promise<NoteDeps> {
  const path = await import('path');
  const { WORKSPACE_ROOT } = await import('@/lib/config');
  const { atomicWriteJson, entryPath } = await import('@/lib/self-followup-store');
  const { default: prisma } = await import('@/lib/db');
  const wake = (await import('@/lib/background-jobs')).defaultWakeDeps();
  return {
    chooms: async () => (await prisma.choom.findMany({ select: { id: true, name: true } })).map((c) => ({ id: c.id, name: c.name })),
    root: WORKSPACE_ROOT,
    queueWake: (entry) => atomicWriteJson(entryPath(entry.choom_id, 'pending', entry.id), entry),
    statePath: path.join(process.cwd(), 'data', 'ha-notes-state.json'),
    // Donny at the desk with one of her chats open: the note goes there and her answer shows in it.
    atHerChat: async (choomId) => {
      const { ownerAtConversation } = await import('@/lib/hologram-bus');
      const chats = await prisma.chat.findMany({ where: { choomId, archived: false }, orderBy: { updatedAt: 'desc' }, take: 20, select: { id: true } });
      return chats.find((c) => ownerAtConversation('chat', c.id))?.id ?? null;
    },
    choomBusy: (name) => wake.choomBusy(name),
    chatNote: (args) => wake.chatNote(args),
  };
}

export function ensureHaEventListener(): void {
  const g = globalThis as unknown as { __choomHaListener?: ListenerState };
  if (g.__choomHaListener?.started || process.env.JEST_WORKER_ID) return;
  const st: ListenerState = { started: true, backoff: BACKOFF_MIN_MS };
  g.__choomHaListener = st;

  const again = (why: string) => {
    st.lastError = why;
    const wait = st.backoff;
    st.backoff = Math.min(BACKOFF_MAX_MS, st.backoff * 2);
    console.warn(`🏠 Home Assistant note listener: ${why}; trying again in ${Math.round(wait / 1000)} s`);
    setTimeout(connect, wait).unref?.();
  };

  async function connect() {
    let settings: { baseUrl: string; accessToken: string } | null = null;
    try { settings = await haSettings(); } catch (e) { return again(`no settings (${(e as Error).message})`); }
    if (!settings) return again('Home Assistant is not configured');
    const url = settings.baseUrl.replace(/^http/i, 'ws').replace(/\/+$/, '') + '/api/websocket';
    let ws: WebSocket;
    try { ws = new WebSocket(url); } catch (e) { return again(`could not open (${(e as Error).message})`); }
    let nextId = 1;
    let pingTimer: ReturnType<typeof setInterval> | undefined;
    let pongTimer: ReturnType<typeof setTimeout> | undefined;
    let closed = false;
    const close = (why: string) => {
      if (closed) return;
      closed = true;
      if (pingTimer) clearInterval(pingTimer);
      if (pongTimer) clearTimeout(pongTimer);
      try { ws.close(); } catch { /* already */ }
      again(why);
    };
    ws.onerror = () => close('connection error');
    ws.onclose = () => close('connection closed');
    ws.onmessage = async (msg) => {
      let m: Record<string, unknown>;
      try { m = JSON.parse(String(msg.data)); } catch { return; }
      if (m.type === 'auth_required') {
        ws.send(JSON.stringify({ type: 'auth', access_token: settings!.accessToken }));
      } else if (m.type === 'auth_invalid') {
        close('Home Assistant refused the token');
      } else if (m.type === 'auth_ok') {
        ws.send(JSON.stringify({ id: nextId++, type: 'subscribe_events', event_type: NOTE_EVENT }));
        st.backoff = BACKOFF_MIN_MS;
        st.connectedAt = new Date().toISOString();
        console.log(`🏠 Home Assistant note listener: listening for ${NOTE_EVENT}`);
        pingTimer = setInterval(() => {
          try { ws.send(JSON.stringify({ id: nextId++, type: 'ping' })); } catch { return close('ping failed'); }
          pongTimer = setTimeout(() => close('no answer to a ping'), PONG_WAIT_MS);
        }, PING_MS);
        pingTimer.unref?.();
      } else if (m.type === 'pong') {
        if (pongTimer) clearTimeout(pongTimer);
      } else if (m.type === 'event') {
        const ev = m.event as { event_type?: string; data?: unknown } | undefined;
        if (ev?.event_type !== NOTE_EVENT) return;
        st.lastEventAt = new Date().toISOString();
        try {
          const r = await deliverHaNote(ev.data, await defaultNoteDeps());
          console.log(`🏠 Home Assistant note → ${r.delivered.join(', ') || 'nobody'}${r.woke.length ? `; woke ${r.woke.join(', ')}${r.inChat?.length ? ` (in the chat Donny has open: ${r.inChat.join(', ')})` : ''}` : ''}${r.held.length ? `; ${r.held.join(', ')} woken lately, note only` : ''}${r.skipped ? ` (${r.skipped})` : ''}`);
        } catch (e) {
          console.warn('🏠 Home Assistant note could not be delivered:', (e as Error).message);
        }
      }
    };
  }

  void connect();
}
