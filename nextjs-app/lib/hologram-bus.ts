/**
 * Live feed of what each Choom is doing, for the Looking Glass hologram on the NUC.
 *
 * runChatTurn() mirrors every chat turn here (web, Signal, rooms, heartbeats, delegation) and
 * GET /api/hologram/events streams it. The hologram shows whoever is talking and speaks her
 * reply in her own voice. With no subscriber connected, publishing is a no-op.
 *
 * Events: turn_start, thinking, tool, image, content (speakable text), retract, done, error,
 * turn_end. Each carries { choom, choomId, chatId, voice, source }, and a room's events also roomId and
 * room (the Chooms in it, so the glass shows only them). A tool event names the sister
 * when Aloy delegates (target); an image event carries the gallery imageId and its kind: selfie,
 * picture, snapshot (a camera) or looking (an image she is analyzing), so the hologram can float it
 * beside her.
 *
 * Voice hand-off: while the hologram posts heartbeats saying it is speaking, browsers on the home
 * network stay quiet (lib/hologram-voice.ts), so a reply is never spoken twice and Chatterbox
 * never renders it twice.
 *
 * Like the web app, the hologram speaks a conversation only while a browser at home has that
 * chat or room open: each content event carries `speak`, decided when it is sent. Rooms the
 * Chooms run on their own, Signal chats and heartbeats are shown but stay silent.
 *
 * A travel glass (choom-glass-player on a laptop away from home, through the tunnel) follows the
 * same feed and plays `speakTravel` instead: the conversations open in a browser in front of it,
 * or begun by talking at it. So only the glass where Donny is speaks, and the home glass keeps
 * quiet while he's away.
 */
import { isSentenceEnd, stripForTTS } from '@/lib/utils';

export interface HologramTurn {
  choom: string;
  choomId: string;
  chatId: string;
  voice: string | null;
  source: 'chat' | 'group' | 'heartbeat' | 'delegation';
  roomId: string | null;
  room?: string[];  // a group turn: the names of the Chooms in the room
}

type HologramEvent = Record<string, unknown>;
type Listener = (event: HologramEvent) => void;

// Kept on globalThis so dev-server hot reloads don't orphan connected subscribers.
const store = globalThis as unknown as {
  __choomHologramListeners?: Set<Listener>;
  __choomHologramVoice?: { voice: boolean; at: number };
  __choomHologramViewing?: Map<string, number>;
  __choomHologramTouched?: Map<string, number>;
  __choomHologramMuted?: boolean;
  __choomTravelGlass?: { voice: boolean; at: number; ip: string };
};
const listeners = (store.__choomHologramListeners ??= new Set<Listener>());

export function subscribeHologram(listener: Listener): () => void {
  listeners.add(listener);
  // A glass that (re)connects while the app is muted learns it first: the mute button sends only
  // changes, so a relaunched glass (every build relaunches it) would otherwise talk over a muted app.
  if (store.__choomHologramMuted) {
    try {
      listener({ type: 'mute', muted: true, time: Date.now() });
    } catch {
      // A broken subscriber must never affect the others.
    }
  }
  return () => {
    listeners.delete(listener);
  };
}

/** Whether a hologram is following the feed (the glass is running). */
export function hologramConnected(): boolean {
  return listeners.size > 0;
}

export function publishHologram(event: HologramEvent): void {
  if (listeners.size === 0) return;
  const stamped = { ...event, time: Date.now() };
  for (const listener of listeners) {
    try {
      listener(stamped);
    } catch {
      // A broken subscriber must never affect the chat turn.
    }
  }
}

// ---- Voice hand-off ------------------------------------------------------------------------
const VOICE_FRESH_MS = 25_000; // the hologram posts every 10 s; two misses and the browsers speak again

export function setHologramVoice(voice: boolean): void {
  store.__choomHologramVoice = { voice, at: Date.now() };
}

export function hologramVoiceActive(): boolean {
  const v = store.__choomHologramVoice;
  return !!v && v.voice && Date.now() - v.at < VOICE_FRESH_MS;
}

/** The web app's mute button, passed on: the hologram stops talking and stays quiet until unmuted. */
export function setHologramMuted(muted: boolean): void {
  store.__choomHologramMuted = muted;
  publishHologram({ type: 'mute', muted });
  // Update the hand-off now rather than at the hologram's next heartbeat, so browsers polling
  // right after an unmute already know the hologram has the voice back (if it's running).
  const v = store.__choomHologramVoice;
  if (v && Date.now() - v.at < VOICE_FRESH_MS) setHologramVoice(!muted);
}

/** Whether the web app's mute is on (as last pressed; unknown after a server restart, so off). */
export function hologramMuted(): boolean {
  return store.__choomHologramMuted === true;
}

// ---- The travel glass ----------------------------------------------------------------------
/**
 * A second glass away from home (choom-glass-player on a laptop, reaching the app through the
 * tunnel) says so in an `X-Choom-Glass: travel` header. Like the one at home it posts voice
 * heartbeats; a browser at the address they come from (the laptop in front of it) hands it the
 * voice and reports what it has open, and talking at it counts as being in front of it.
 */
export type GlassPlace = 'home' | 'travel';

/** The client's own address, as the tunnel passes it on ('' if none). */
export function forwardedFor(request: Request): string {
  return (request.headers.get('x-forwarded-for') ?? '').split(',')[0].trim().replace(/^::ffff:/, '');
}

/** The travel glass's player itself: only from away, and with its header. */
export function fromTravelGlass(request: Request): boolean {
  return requestFromAway(request) && request.headers.get('x-choom-glass') === 'travel';
}

export function setTravelGlassVoice(voice: boolean, ip: string): void {
  store.__choomTravelGlass = { voice, at: Date.now(), ip };
}

/** The travel glass is running with its voice on (a fresh heartbeat). */
export function travelGlassActive(): boolean {
  const t = store.__choomTravelGlass;
  return !!t && t.voice && Date.now() - t.at < VOICE_FRESH_MS;
}

/** The travel glass is running (a fresh heartbeat, its voice on or muted). */
export function travelGlassRunning(): boolean {
  const t = store.__choomTravelGlass;
  return !!t && Date.now() - t.at < VOICE_FRESH_MS;
}

/**
 * A browser away from home in front of the travel glass: one at the address its heartbeats come
 * from. A laptop's browser and its player can reach the tunnel over different IP versions (IPv6
 * for one, IPv4 for the other); those addresses can't be compared, so it counts as there.
 */
export function atTravelGlass(request: Request): boolean {
  const t = store.__choomTravelGlass;
  if (!requestFromAway(request) || !t || Date.now() - t.at >= VOICE_FRESH_MS) return false;
  const ip = forwardedFor(request);
  if (!ip || !t.ip || ip === t.ip) return true;
  return ip.includes(':') !== t.ip.includes(':');
}

// ---- Donny talking to them -----------------------------------------------------------------
/**
 * Donny typing to a Choom or talking into the mic (from the chat input at home): the hologram
 * shows her listening until it hears that he stopped, or until her turn starts.
 */
export function setHologramListening(e: {
  listening: boolean;
  source: 'mic' | 'typing';
  choom: string | null;
  chatId: string | null;
  roomId: string | null;
}): void {
  publishHologram({ type: 'listening', ...e });
}

const PRIVATE_IP = /^(127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|::1$|fe80:|fc|fd)/i;
// Tailscale's addresses (100.64.0.0/10, and fd7a:115c:a1e0::/48 inside the private fc00::/7) are a
// device of his reaching the app over the tailnet, from away: at home everything uses the home network.
const TAILSCALE_IP = /^(100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.|fd7a:115c:a1e0:)/i;

/**
 * True when a request came from away from home: through ngrok, over Tailscale, or from a public
 * address. Nobody is in front of the hologram then, so it neither takes that browser's voice nor
 * reacts to it. (Next puts the socket's own address in x-forwarded-for when no proxy did.)
 */
export function requestFromAway(request: Request): boolean {
  const host = request.headers.get('host') ?? '';
  if (/ngrok/i.test(host)) return true;
  const forwarded = (request.headers.get('x-forwarded-for') ?? '').split(',')[0].trim().replace(/^::ffff:/, '');
  return forwarded !== '' && (TAILSCALE_IP.test(forwarded) || !PRIVATE_IP.test(forwarded));
}

// ---- What browsers have open (at home, or in front of the travel glass) --------------------
const viewing = (store.__choomHologramViewing ??= new Map<string, number>());

/** A browser at home (or at the travel glass) has this chat or room open (each hand-off poll, every 10 s). */
export function markViewing(kind: 'chat' | 'room', id: string, place: GlassPlace = 'home'): void {
  viewing.set(`${place}:${kind}:${id}`, Date.now());
}

function isViewing(kind: 'chat' | 'room', id: string | null, place: GlassPlace): boolean {
  const at = id ? viewing.get(`${place}:${kind}:${id}`) : undefined;
  return at !== undefined && Date.now() - at < VOICE_FRESH_MS;
}

// When someone last used (keys, mouse, touch) a page that had the conversation open, per conversation.
const touched = (store.__choomHologramTouched ??= new Map<string, number>());
const AT_SCREEN_MS = 5 * 60_000;

/** A page with this chat or room open was used `idleSeconds` ago (the same hand-off poll, lib/hologram-voice.ts). */
export function markTouched(kind: 'chat' | 'room', id: string, idleSeconds: number, place: GlassPlace = 'home'): void {
  const key = `${place}:${kind}:${id}`;
  const at = Date.now() - Math.max(0, idleSeconds) * 1000;
  if (at > (touched.get(key) ?? 0)) touched.set(key, at);
}

/**
 * Donny is at this conversation: a browser at home (or the travel glass) has it open AND someone used
 * that page in the last 5 minutes. Open alone isn't enough: Eve's chat stayed open on the desk while he
 * was outside bolting down beams, and her background-job news would have stayed on that screen
 * (2026-11-29). A page from before this change reports no use, so it counts as nobody there.
 */
export function ownerAtConversation(kind: 'chat' | 'room', id: string): boolean {
  return (['home', 'travel'] as GlassPlace[]).some((place) => {
    if (!isViewing(kind, id, place)) return false;
    return Date.now() - (touched.get(`${place}:${kind}:${id}`) ?? 0) < AT_SCREEN_MS;
  });
}

function isOpen(turn: HologramTurn, place: GlassPlace): boolean {
  if (turn.source === 'chat') return isViewing('chat', turn.chatId, place);
  if (turn.source === 'group') return isViewing('room', turn.roomId, place);
  return false; // heartbeats and delegation are shown, never spoken
}

/**
 * While the travel glass runs, Donny is in front of it: it speaks what's open there (on the laptop,
 * or begun at its mic), and the glass at home says nothing, even for a conversation a browser at home
 * still has open. Her chat left open on the desk at home made the home glass answer "OK Genesis" said
 * at the travel glass too (2026-10-28); a tab forgotten at home would have it talk to an empty house
 * while he's away.
 */
function shouldSpeak(turn: HologramTurn, place: GlassPlace = 'home'): boolean {
  if (place === 'travel') return isOpen(turn, 'travel');
  return isOpen(turn, 'home') && !travelGlassRunning();
}

// ---- Turn mirroring ------------------------------------------------------------------------
/**
 * Gathers streamed reply text into speakable pieces exactly as the web client's StreamingTTS
 * does: think blocks and fenced code are skipped, a piece goes out at each sentence end, and a
 * large delivered chunk is split into ~350-character groups of whole sentences.
 */
class SpeechSegmenter {
  private buffer = '';
  private fullText = '';
  private insideThinking = false;
  private insideCodeBlock = false;

  constructor(private readonly emit: (text: string) => void) {}

  onToken(token: string): void {
    this.buffer += token;
    this.fullText += token;

    if (/<think>/i.test(this.buffer) || /\[think\]/i.test(this.buffer)) {
      this.insideThinking = true;
      this.buffer = this.buffer.replace(/<think>[\s\S]*/i, '').replace(/\[think\][\s\S]*/i, '');
    }
    if (this.insideThinking) {
      if (/<\/think>/i.test(this.buffer) || /\[\/think\]/i.test(this.buffer)) {
        this.insideThinking = false;
        this.buffer = this.buffer.replace(/[\s\S]*<\/think>/i, '').replace(/[\s\S]*\[\/think\]/i, '');
      } else {
        this.buffer = '';
        return;
      }
    }

    // Fence-count parity over everything so far: odd = inside a code block.
    const wasInsideCodeBlock = this.insideCodeBlock;
    this.insideCodeBlock = (this.fullText.match(/```/g) || []).length % 2 === 1;
    if (this.insideCodeBlock) {
      this.buffer = '';
      return;
    }
    if (wasInsideCodeBlock) {
      // Keep only what follows the closing fence. A fence split across tokens leaves stray
      // backticks at the start of the buffer; drop those too.
      const parts = this.buffer.split('```');
      this.buffer = parts[parts.length - 1].replace(/^`+/, '');
      if (!this.buffer.trim()) {
        this.buffer = '';
        return;
      }
    }

    if (isSentenceEnd(this.buffer)) {
      this.say(this.buffer);
      this.buffer = '';
    } else if (this.buffer.length > 600 && !this.buffer.includes('```')) {
      const pieces = this.buffer.match(/[\s\S]*?[.!?…](?:["')\]]*)(?:\s+|$)/g) || [];
      if (pieces.length > 0) {
        let group = '';
        for (const piece of pieces) {
          group += piece;
          if (group.length >= 350) {
            this.say(group);
            group = '';
          }
        }
        if (group.trim()) this.say(group);
        this.buffer = this.buffer.slice(pieces.join('').length);
      }
    }
  }

  flush(): void {
    if (this.buffer.trim()) this.say(this.buffer);
    this.buffer = '';
  }

  reset(): void {
    this.buffer = '';
    this.fullText = '';
    this.insideThinking = false;
    this.insideCodeBlock = false;
  }

  private say(raw: string): void {
    const text = stripForTTS(raw.trim());
    if (text) this.emit(text);
  }
}

/**
 * Start mirroring one chat turn. Feed it every SSE event the turn sends (event), and call end()
 * when the turn finishes. Cheap when nobody is subscribed. `prompt` is what Donny (or the room)
 * just said: the hologram reads its feeling so she can react before she answers. Only the start
 * event carries it, trimmed.
 */
export function startHologramTurn(
  turn: HologramTurn,
  prompt?: string,
): { event: (data: Record<string, unknown>) => void; end: () => void } {
  const speech = new SpeechSegmenter((text) =>
    publishHologram({ type: 'content', ...turn, text, speak: shouldSpeak(turn), speakTravel: shouldSpeak(turn, 'travel') }));
  const said = (turn.source === 'chat' || turn.source === 'group') && prompt ? prompt.slice(0, 500) : undefined;
  publishHologram({ type: 'turn_start', ...turn, ...(said ? { prompt: said } : {}) });
  // Which tool made the next image: a self-portrait, a camera snapshot, or any other picture.
  let lastTool: string | null = null;
  let selfPortrait = false;
  return {
    event(data) {
      if (listeners.size === 0) return;
      switch (data.type) {
        case 'content':
          if (typeof data.content === 'string') speech.onToken(data.content);
          break;
        case 'retract_partial':
          speech.reset();
          publishHologram({ type: 'retract', ...turn });
          break;
        case 'thinking':
          publishHologram({ type: 'thinking', ...turn });
          break;
        case 'tool_call': {
          const call = data.toolCall as { name?: unknown; arguments?: unknown } | undefined;
          const name = typeof call?.name === 'string' ? call.name : null;
          const args = (call?.arguments && typeof call.arguments === 'object' ? call.arguments : {}) as Record<string, unknown>;
          lastTool = name;
          if (name === 'generate_image') selfPortrait = args.self_portrait === true;
          const target = name === 'delegate_to_choom' && typeof args.choom_name === 'string' ? args.choom_name : null;
          publishHologram({ type: 'tool', ...turn, tool: name, ...(target ? { target } : {}) });
          if (name === 'analyze_image' && typeof args.image_id === 'string') {
            publishHologram({ type: 'image', ...turn, imageId: args.image_id, kind: 'looking' });
          }
          break;
        }
        case 'tool_result': {
          // A tool that failed (an error, or success: false): she makes a face at her own mishap.
          const r = data.toolResult as { name?: unknown; error?: unknown; result?: unknown } | undefined;
          const body = r?.result && typeof r.result === 'object' ? r.result as Record<string, unknown> : null;
          if (r && (r.error || body?.success === false)) {
            publishHologram({ type: 'tool_failed', ...turn, tool: typeof r.name === 'string' ? r.name : null });
          }
          break;
        }
        case 'image_generated':
          if (typeof data.imageId === 'string') {
            const kind = lastTool === 'ha_get_camera_snapshot' ? 'snapshot' : selfPortrait ? 'selfie' : 'picture';
            publishHologram({ type: 'image', ...turn, imageId: data.imageId, kind });
          }
          selfPortrait = false;
          break;
        case 'done':
          speech.flush();
          publishHologram({ type: 'done', ...turn });
          break;
        case 'error':
          publishHologram({ type: 'error', ...turn });
          break;
      }
    },
    end() {
      publishHologram({ type: 'turn_end', ...turn });
    },
  };
}
