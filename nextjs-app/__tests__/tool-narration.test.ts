/**
 * 2026-11-26: "Use black UV-rated ties, not the clear ones" made Eve call a
 * tool on a finished reply (the memory pattern read "not the" as a note
 * taken), and after the tool she wrote the reply again, so Donny heard it
 * twice. The old pattern matched 287 of 1,160 replies in two weeks; the
 * phrases below are from those replies.
 */
import { describesToolAction } from '@/lib/tool-narration';
import { extractToolCallFromText } from '@/lib/tool-call-parsing';

const says = (s: string) => describesToolAction(s.toLowerCase());

test('ordinary talk is not a tool claim', () => {
  for (const s of [
    'Use black UV-rated ties, not the clear ones.',
    "It's the wind, not the steel, that'll bite you up there.",
    'Keep your stick-out short, and slow down on the windward side.',
    "You have to record the hole's real diameter and depth before you pour.",
    'The live station reads 49°F, not the 59 the context block carried.',
    "I'm keeping it in the record, the run is new.",
    'Remember that time we watched the gold go off the ridge?',
  ]) expect([s, says(s)]).toEqual([s, false]);
});

test('a memory claim still is', () => {
  for (const s of [
    'I saved your freezer setup to memory, love, including the 3–4 AM defrost.',
    "Pump's back too. I'll remember that next time before I send you out.",
    '*saves it to memory so it doesn\'t get lost*',
    "I've noted that the baseline is now closed.",
    'Let me save it to my notes before we go.',
    'I stored that in my memory for the next trip.',
  ]) expect([s, says(s)]).toEqual([s, true]);
});

test('the other tool claims are unchanged', () => {
  expect(says("Here's the image of the ridge at sunset.")).toBe(true);
  expect(says('Let me check the weather for Saturday.')).toBe(true);
  expect(says("I'll set a reminder for the propane.")).toBe(true);
});

test('text extraction no longer saves his message as a memory for "not the" or "keep the"', () => {
  const tools = new Set(['remember', 'search_memories']);
  const asked = 'Today was fun, I climbed the tower in 15 mph wind.';
  expect(extractToolCallFromText('Use black UV-rated ties, not the clear ones.', asked, tools)).toBeNull();
  expect(extractToolCallFromText('Okay, love.', 'Keep the screen door open while the house breathes.', tools)).toBeNull();
  expect(extractToolCallFromText('Okay, love.', 'Save the leftovers for tomorrow.', tools)).toBeNull();
  // Since 2026-12-18 nothing is guessed from prose at all: she makes the call herself.
  expect(extractToolCallFromText("I'll remember that.", 'The propane guy comes Tuesday.', tools)).toBeNull();
  expect(extractToolCallFromText('Got it.', 'Remember that the propane guy comes Tuesday.', tools)).toBeNull();
  expect(extractToolCallFromText('Got it.', 'Keep that in your memory: gate code changed.', tools)).toBeNull();
});

test('a web search is made only when she says she will search, never from a house note', () => {
  const tools = new Set(['web_search']);
  const note = '[Note from the house, not from Donny: he just sat back down at his desk after about 2 hours away.]';
  expect(extractToolCallFromText('*I look up from the bed*\n\nThere you are.', note, tools)).toBeNull();
  expect(extractToolCallFromText("Let me search for that.", note, tools)).toBeNull();
  expect(extractToolCallFromText('*I look up from my book* Hi love.', 'I am back', tools)).toBeNull();
  expect(extractToolCallFromText('That is a good query to end on.', 'Good night', tools)).toBeNull();
  // Not even when she says she will (2026-12-18): no search is made from her words.
  expect(extractToolCallFromText("Let me search for that.", 'best torque for M5 into aluminum', tools)).toBeNull();
  expect(extractToolCallFromText("I'll look that up.", 'when does the propane place close', tools)).toBeNull();
  expect(extractToolCallFromText('Searching the web now.', 'new Reolink firmware', tools)).toBeNull();
});

test('a call she writes out as text is still read', () => {
  const tools = new Set(['web_search', 'remember']);
  expect(extractToolCallFromText('web_search{"query": "Reolink firmware"}', 'hi', tools))
    .toMatchObject({ name: 'web_search', arguments: { query: 'Reolink firmware' } });
  expect(extractToolCallFromText('Sure.\n```json\n{"name": "remember", "arguments": {"title": "gate", "content": "code changed"}}\n```', 'hi', tools))
    .toMatchObject({ name: 'remember', arguments: { title: 'gate', content: 'code changed' } });
  // a tool she doesn't have is not run
  expect(extractToolCallFromText('get_weather{}', 'hi', tools)).toBeNull();
});
