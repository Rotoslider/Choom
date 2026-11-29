/**
 * 2026-11-29: Genesis shot the homestead with the tower camera, moved it to
 * the "gate" preset and shot again. The room kept her FIRST picture, Donny
 * said it wasn't the gate, and she owned up to a mistake she hadn't made.
 * A turn's last picture is the one the room keeps.
 */
const mockFetch = jest.fn();
jest.mock('undici', () => ({ Agent: class {}, fetch: (...a: unknown[]) => mockFetch(...a) }));

import { runSpeakerTurn } from '@/lib/group-chat-runner';

function sse(events: Array<Record<string, unknown>>): Response {
  const body = events.map(e => `data: ${JSON.stringify(e)}\n`).join('');
  return new Response(new ReadableStream({
    start(c) { c.enqueue(new TextEncoder().encode(body)); c.close(); },
  }), { status: 200 });
}

test("the room keeps the turn's last picture", async () => {
  mockFetch.mockResolvedValueOnce(sse([
    { type: 'image_generated', imageUrl: 'data:image/jpeg;base64,SE9NRVNURUFE', imageId: 'homestead' },
    { type: 'image_generated', imageUrl: 'data:image/jpeg;base64,R0FURQ==', imageId: 'gate' },
    { type: 'content', content: 'Gate is closed, nobody at it.' },
    { type: 'done', content: 'Gate is closed, nobody at it.' },
  ]));
  const send = jest.fn();
  const r = await runSpeakerTurn({
    baseUrl: 'http://localhost:3000', choomId: 'g', speakerName: 'Genesis', scratchChatId: 's',
    transcript: [{ authorChoomId: null, authorName: 'Donny', content: 'Grab a gate snapshot' }] as never,
    participantNames: ['Genesis', 'Aloy'], settings: {}, timeoutMs: 30_000, send,
  });
  expect(r.imageId).toBe('gate');
  expect(r.imageUrl).toBe('data:image/jpeg;base64,R0FURQ==');
  // Both still went out live as she took them.
  expect(send.mock.calls.filter(([e]) => e.type === 'speaker_image')).toHaveLength(2);
});
