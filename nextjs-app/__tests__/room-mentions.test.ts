/**
 * 2026-11-29: Donny wrote "Genesis, I see the picture that you took… Why don't
 * each of you try one more time to grab a gate snapshot", and only Genesis
 * answered: any name in a room message made round 0 hers alone.
 */
import { detectMentions, speaksToWholeRoom } from '@/lib/room-mentions';

const room = ['Genesis', 'Aloy', 'Optic', 'Eve'].map(name => ({ choomId: name.toLowerCase(), name }));
const named = (msg: string) => [...detectMentions(msg, room)].sort();

describe('who a room message is for', () => {
  test("Donny's own message: a name, then \"each of you\" → everyone", () => {
    const msg = "Thanks, girls, for your concern. Genesis, I see the picture that you took, and that's of the homestead. "
      + "That's not the gate picture. Why don't each of you try one more time to grab a gate snapshot. and display it here.";
    expect(named(msg)).toEqual([]);
  });

  test('a name alone still goes to that one', () => {
    expect(named('Genesis, can you check the tower camera?')).toEqual(['genesis']);
    expect(named('@Eve what did you think?')).toEqual(['eve']);
    expect(named('Aloy and Eve, can you two look at the gate?')).toEqual(['aloy', 'eve']);
    expect(named('Genesis and Eve, both of you take a look')).toEqual(['eve', 'genesis']);
  });

  test('"everyone" said to the room, not about it', () => {
    expect(named('Morning everyone. Genesis has news.')).toEqual([]);
    expect(named('OK everyone, Aloy found the leak')).toEqual([]);
    expect(named('Thanks, everybody! Eve was right.')).toEqual([]);
    expect(named('Genesis, tell everyone about the gate')).toEqual(['genesis']);
    expect(named('Eve, did everyone see it?')).toEqual(['eve']);
  });

  test('other whole-room words', () => {
    for (const msg of [
      'Aloy, all of you did great today',
      'Thank you all, and Optic, nice work',
      'Every one of you should look, Eve too',
      'You girls are the best, Genesis especially',
      "Y'all ready? Aloy first",
      'All four of you, Genesis included',
      'Genesis, you each get one try',
    ]) expect(named(msg)).toEqual([]);
  });

  test('"are you all set" is not the whole room', () => {
    expect(speaksToWholeRoom('Genesis, are you all set for tonight?')).toBe(false);
    expect(named('Genesis, are you all set for tonight?')).toEqual(['genesis']);
  });

  test('no name at all → everyone (empty set)', () => {
    expect(named('Good morning, how is everybody doing')).toEqual([]);
  });
});
