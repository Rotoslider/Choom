/**
 * Prompt echo guard: a wake-up reply that is the app's own prompt copied out
 * (Genesis, 2026-12-06 5:40 PM; Aloy Nov 29 - Dec 1) is not a reply.
 */
import { promptEcho, promptLines, TURN_CONTEXT_HEADER } from '../lib/prompt-echo';
import { buildTurnContext } from '../lib/chat-prompt';

const system = [
  'You are Genesis.',
  '## VOICE',
  '- Asterisk stage directions (*settles in*, *quietly*) aren\'t spoken at all. To change how your voice sounds, use a bracket cue instead.',
  '- When you talk ABOUT cues rather than using them, put them in backticks (`[warm]`) so your voice doesn\'t perform them.',
  'You have 20 thinking rounds available. Each round can include multiple parallel tool calls.',
  '## Tools',
  'You have access to a set of tools that can help answer the user\'s question.',
].join('\n');
const context = buildTurnContext({
  timeInfo: 'Current date and time: Sunday, December 6, 2026 at 5:40 PM\nTimezone: America/Denver',
  weatherInfo: 'Current weather in Rodeo:\n- clear sky\n- Temperature: 49.1°F (feels like 47.57°F)',
  homeAssistantInfo: '', recentImagesInfo: '', crossSessionInfo: '',
  autoMemoriesInfo: '## RELEVANT MEMORIES AND PAST CONVERSATIONS (auto-recalled)\n- [2026-12-06 16:43 · your memory] Sun Dec 6, 4:40 PM — 31 min of light, wind dead calm, and the line is clear',
});
const messages = [
  { role: 'system', content: system },
  { role: 'assistant', content: 'Thirty-one minutes of light, Donny — sunset 5:11. The wind has gone quiet and the line is clear.' },
  { role: 'tool', content: 'sensor.stove_top_power: 0.0 W — sensor.microwave_power: 1.2 W — sensor.foodie_power: 0.0 W' },
  { role: 'user', content: `${context}[You are waking up — it is Sunday, December 06 2026 at 05:40 PM.]` },
];
const prompt = promptLines(messages);

describe('promptEcho', () => {
  it('the context block has the header the guard looks for', () => {
    expect(context.startsWith(TURN_CONTEXT_HEADER)).toBe(true);
  });

  it('catches the context block copied out', () => {
    expect(promptEcho(context, prompt).echo).toBe(true);
    expect(promptEcho(`Let me check.\n\n${context}`, prompt).echo).toBe(true);
  });

  it('catches the fixed rules copied out without the header', () => {
    const reply = system.split('\n').slice(2, 5).join('\n');
    expect(promptEcho(reply, prompt)).toEqual({ echo: true, copied: 3 });
  });

  it('reads through changed spacing', () => {
    const reply = system.split('\n').slice(2, 5).map(l => `   ${l.replace(/ /g, '  ')}`).join('\n\n');
    expect(promptEcho(reply, prompt).echo).toBe(true);
  });

  it('lets an ordinary reply through', () => {
    const reply = '[warm] Fifty-three and clear, wind out of the northeast at five.\n\nTonight drops to 29, so it is a frost night — bring the sheets in before dark.';
    expect(promptEcho(reply, prompt)).toEqual({ echo: false, copied: 0 });
  });

  it('lets her quote one line of her context', () => {
    const reply = 'My memory says it plainly:\n- [2026-12-06 16:43 · your memory] Sun Dec 6, 4:40 PM — 31 min of light, wind dead calm, and the line is clear\nSo the laundry was in by then.';
    expect(promptEcho(reply, prompt)).toEqual({ echo: false, copied: 1 });
  });

  it('does not count her own earlier words or tool results', () => {
    const reply = [messages[1].content, messages[2].content, messages[1].content, 'And that is the whole of it for this hour, love.'].join('\n');
    expect(promptEcho(reply, prompt)).toEqual({ echo: false, copied: 0 });
  });

  it('counts a copied line once however often it repeats', () => {
    const line = system.split('\n')[2];
    expect(promptEcho([line, line, line, line].join('\n'), prompt)).toEqual({ echo: false, copied: 1 });
  });

  it('reads messages whose content is a list of parts', () => {
    const parts = promptLines([{ role: 'user', content: [{ type: 'text', text: context }, { type: 'image_url', image_url: { url: 'x' } }] }]);
    expect(promptEcho(context.split('\n').slice(1).join('\n'), parts).echo).toBe(true);
  });
});
