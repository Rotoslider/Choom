/**
 * 2026-12-14, Donny: the girls should be able to create reminders for him on their own ("that
 * does help me"), with a double check: "are you sure you want to create a reminder for Donny".
 * So: his own ask sets it at once; her own idea is shown back first and set with confirm=true.
 */
import RemindersHandler from '@/skills/core/reminders/handler';
import { tools } from '@/skills/core/reminders/tools';

describe('create_reminder: one double check when it is her own idea', () => {
  const posted: Array<Record<string, unknown>> = [];
  const realFetch = global.fetch;
  beforeAll(() => {
    global.fetch = jest.fn(async (_url: unknown, init?: { method?: string; body?: string }) => {
      if (init?.method === 'POST') { posted.push(JSON.parse(init.body || '{}')); return { ok: true, json: async () => ({ success: true }), text: async (): Promise<string> => '' }; }
      return { ok: true, json: async () => [], text: async (): Promise<string> => '' };
    }) as unknown as typeof fetch;
  });
  afterAll(() => { global.fetch = realFetch; });
  beforeEach(() => { posted.length = 0; });

  const h = new RemindersHandler() as unknown as { execute: (c: unknown, ctx: unknown) => Promise<{ result?: unknown; error?: string }> };
  const parse = (r: { result?: unknown }) => (typeof r.result === 'string' ? JSON.parse(r.result) : r.result) as Record<string, unknown>;
  const call = (args: Record<string, unknown>) => ({ id: 't', name: 'create_reminder', arguments: args });
  const HEATER = 'Pump heater: flip it on before bed, tonight is 22°F.';

  test('confirm is a parameter', () => {
    expect(Object.keys(tools.find(t => t.name === 'create_reminder')?.parameters.properties || {})).toContain('confirm');
  });

  test('her own idea: nothing is set, and she is shown what he would get', async () => {
    const r = parse(await h.execute(call({ text: HEATER, time: '9:45 PM' }), { message: "the show just ended. I'll shut down the house and be right there" }));
    expect(r.created).toBe(false);
    expect(r.needs_confirm).toBe(true);
    expect(r.would_send).toBe(HEATER);
    expect(String(r.message)).toContain('Are you sure you want to create this reminder for Donny?');
    expect(String(r.message)).toContain('confirm=true');
    expect(posted).toHaveLength(0);
  });

  test('confirmed: it is set, and the result names its undo', async () => {
    const r = parse(await h.execute(call({ text: HEATER, time: '9:45 PM', confirm: true }), { message: 'goodnight' }));
    expect(r.success).toBe(true);
    expect(posted).toHaveLength(1);
    expect(posted[0].text).toBe(HEATER);
    expect(String(r.message)).toContain('cancel_reminder');
  });

  test('he asked: set at once, no second call', async () => {
    const r = parse(await h.execute(call({ text: 'Call the pharmacy.', time: '3:00 PM' }), { message: 'remind me at 3pm to call the pharmacy' }));
    expect(r.needs_confirm).toBeUndefined();
    expect(posted).toHaveLength(1);
  });

  test('no time given: the check says it would go in 30 minutes', async () => {
    const r = parse(await h.execute(call({ text: 'Drink some water.' }), { message: '' }));
    expect(String(r.message)).toContain('30 minutes from now');
    expect(posted).toHaveLength(0);
  });
});
