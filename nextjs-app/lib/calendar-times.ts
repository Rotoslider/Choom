/**
 * Calendar times as Donny lives them (America/Denver).
 *
 * 2026-11-29, Donny: "I have a calendar event for one day and they see it 5pm
 * the day before." Google gives an all-day event as a bare date
 * ("2026-12-01"). `new Date("2026-12-01")` is midnight UTC, which in Denver is
 * 5 PM the day before, so "Doctor in Animas" (all day, Tue Dec 1) reached the
 * Chooms as "Mon, Nov 30, 5:00 PM". A bare date is a day on the calendar, not
 * a moment, so it is shown as that day and never converted.
 */

export const CALENDAR_ZONE = 'America/Denver';

const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;
const WALL_CLOCK = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?$/;
const DAY_MS = 24 * 60 * 60 * 1000;

export function isDateOnly(value: string | undefined | null): boolean {
  return !!value && DATE_ONLY.test(value.trim());
}

function dayLabel(utcMidnight: number): string {
  return new Date(utcMidnight).toLocaleDateString('en-US', {
    weekday: 'short', month: 'short', day: 'numeric', timeZone: 'UTC',
  });
}

function dateOnlyMs(value: string): number | null {
  const m = DATE_ONLY.exec(value.trim());
  return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) : null;
}

/**
 * When an event happens, in words: "Tue, Dec 1, all day",
 * "Tue, Dec 1 – Thu, Dec 3, all day" or "Fri, Dec 4, 9:00 AM".
 * Google's all-day end date is the day AFTER the last day.
 */
export function formatEventWhen(start: string | undefined | null, end?: string | undefined | null): string {
  if (!start) return 'All day';
  const startDay = dateOnlyMs(start);
  if (startDay !== null) {
    const endDay = end ? dateOnlyMs(end) : null;
    const lastDay = endDay !== null ? endDay - DAY_MS : startDay;
    return lastDay > startDay
      ? `${dayLabel(startDay)} – ${dayLabel(lastDay)}, all day`
      : `${dayLabel(startDay)}, all day`;
  }
  const t = new Date(start);
  if (Number.isNaN(t.getTime())) return start;
  return t.toLocaleString('en-US', {
    weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: CALENDAR_ZONE,
  });
}

/**
 * The end Google gets when a Choom leaves end_time out: the next day for an
 * all-day event, one hour later for a timed one.
 *
 * The old code ran a wall-clock start ("2026-12-04T09:00:00", which Google
 * reads in Denver) through toISOString(), which gives UTC, then sent that
 * back as Denver time: a 9 AM event ended at 5 PM. A wall-clock start now
 * gets a wall-clock end; a start with an offset or Z gets an exact moment.
 */
export function defaultEventEnd(startTime: string, allDay: boolean): string {
  const s = startTime.trim();
  if (allDay) {
    const day = /^(\d{4})-(\d{2})-(\d{2})/.exec(s);
    if (!day) return s;
    return new Date(Date.UTC(+day[1], +day[2] - 1, +day[3] + 1)).toISOString().slice(0, 10);
  }
  const wall = WALL_CLOCK.exec(s);
  if (wall) {
    const next = Date.UTC(+wall[1], +wall[2] - 1, +wall[3], +wall[4] + 1, +wall[5], +(wall[6] || 0));
    return new Date(next).toISOString().slice(0, 19);
  }
  const t = new Date(s);
  if (Number.isNaN(t.getTime())) return s; // Google says what is wrong with it
  return new Date(t.getTime() + 60 * 60 * 1000).toISOString();
}
