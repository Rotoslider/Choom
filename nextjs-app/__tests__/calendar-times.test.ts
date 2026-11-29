/**
 * 2026-11-29, Donny: "I have a calendar event for one day and they see it 5pm
 * the day before." "Doctor in Animas" (all day, Tue Dec 1) reached the Chooms
 * as "Mon, Nov 30, 5:00 PM": the bare date was read as midnight UTC.
 */
import { defaultEventEnd, formatEventWhen, isDateOnly } from '@/lib/calendar-times';

describe('formatEventWhen', () => {
  test('an all-day event is its own day, not 5 PM the day before', () => {
    expect(formatEventWhen('2026-12-01', '2026-12-02')).toBe('Tue, Dec 1, all day');
    expect(formatEventWhen('2026-11-30', '2026-12-01')).toBe('Mon, Nov 30, all day');
    expect(formatEventWhen('2026-12-01')).toBe('Tue, Dec 1, all day');
  });

  test('a multi-day all-day event names its last day (Google gives the day after)', () => {
    expect(formatEventWhen('2026-12-24', '2026-12-27')).toBe('Thu, Dec 24 – Sat, Dec 26, all day');
  });

  test('timed events are shown in Denver time, whatever offset they come with', () => {
    // \s: newer ICU puts a narrow no-break space before AM/PM
    expect(formatEventWhen('2026-12-04T09:00:00-07:00', '2026-12-04T10:00:00-07:00')).toMatch(/^Fri, Dec 4, 9:00\sAM$/);
    expect(formatEventWhen('2026-12-04T16:00:00Z')).toMatch(/^Fri, Dec 4, 9:00\sAM$/);
    expect(formatEventWhen('2026-07-04T18:30:00-06:00')).toMatch(/^Sat, Jul 4, 6:30\sPM$/);
  });

  test('nothing or nonsense', () => {
    expect(formatEventWhen('')).toBe('All day');
    expect(formatEventWhen(undefined)).toBe('All day');
    expect(formatEventWhen('next tuesday')).toBe('next tuesday');
  });
});

describe('defaultEventEnd', () => {
  test('a wall-clock start ends an hour later on the same clock (was 5 PM for a 9 AM start)', () => {
    expect(defaultEventEnd('2026-12-04T09:00:00', false)).toBe('2026-12-04T10:00:00');
    expect(defaultEventEnd('2026-12-04T09:30', false)).toBe('2026-12-04T10:30:00');
    expect(defaultEventEnd('2026-12-31T23:30:00', false)).toBe('2027-01-01T00:30:00');
  });

  test('a start with an offset or Z ends an hour later as an exact moment', () => {
    expect(new Date(defaultEventEnd('2026-12-04T09:00:00-07:00', false)).toISOString()).toBe('2026-12-04T17:00:00.000Z');
    expect(defaultEventEnd('2026-12-04T16:00:00Z', false)).toBe('2026-12-04T17:00:00.000Z');
  });

  test('an all-day event ends the next day', () => {
    expect(defaultEventEnd('2026-12-01', true)).toBe('2026-12-02');
    expect(defaultEventEnd('2026-12-31', true)).toBe('2027-01-01');
    expect(defaultEventEnd('2027-02-28', true)).toBe('2027-03-01');
  });

  test('isDateOnly', () => {
    expect(isDateOnly('2026-12-01')).toBe(true);
    expect(isDateOnly(' 2026-12-01 ')).toBe(true);
    expect(isDateOnly('2026-12-01T09:00:00')).toBe(false);
    expect(isDateOnly(undefined)).toBe(false);
  });
});
