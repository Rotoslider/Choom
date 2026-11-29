/**
 * ownerAtConversation (lib/hologram-bus.ts, 2026-11-29): a chat open on a screen at home counts as
 * Donny being there only if someone used that page in the last 5 minutes. Eve's chat was left open on
 * the desk while he was outside, and her background job's news stayed on that screen.
 */
import { markTouched, markViewing, ownerAtConversation } from '@/lib/hologram-bus';

describe('ownerAtConversation', () => {
  it('open and used lately: he is there', () => {
    markViewing('chat', 'c-used');
    markTouched('chat', 'c-used', 30);
    expect(ownerAtConversation('chat', 'c-used')).toBe(true);
  });

  it('open but untouched for 10 minutes, or never: nobody there', () => {
    markViewing('chat', 'c-idle');
    markTouched('chat', 'c-idle', 600);
    expect(ownerAtConversation('chat', 'c-idle')).toBe(false);
    markViewing('chat', 'c-old-page');
    expect(ownerAtConversation('chat', 'c-old-page')).toBe(false);
  });

  it('used, but the chat is not open anywhere: nobody there', () => {
    markTouched('chat', 'c-closed', 5);
    expect(ownerAtConversation('chat', 'c-closed')).toBe(false);
  });

  it('the travel glass counts too, and a later report never moves the last use back', () => {
    markViewing('chat', 'c-travel', 'travel');
    markTouched('chat', 'c-travel', 10, 'travel');
    markTouched('chat', 'c-travel', 900, 'travel');
    expect(ownerAtConversation('chat', 'c-travel')).toBe(true);
  });
});
