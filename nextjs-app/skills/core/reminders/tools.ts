import type { ToolDefinition } from '@/lib/types';

export const tools: ToolDefinition[] = [
  {
    name: 'create_reminder',
    description:
      'USER-FACING reminder: sends DONNY a Signal message at a future time. DECISION RULE — who is the message for? If it is for Donny ("remind me…", "set a reminder…", "let me know when…") use this. If it is a note to YOURSELF to revisit/check back/follow up later, use schedule_self_followup instead (that gives future-you a fresh turn and does NOT ping Donny). When in doubt, it is probably a self-followup. The reminder text should be written TO Donny (second person), never about yourself.',
    parameters: {
      type: 'object',
      properties: {
        text: {
          type: 'string',
          description: 'The reminder message text',
        },
        minutes_from_now: {
          type: 'number',
          description: 'Minutes from now to trigger the reminder (e.g. 30 for "in 30 minutes")',
        },
        confirm: {
          type: 'boolean',
          description: 'You may set a reminder for Donny on your own when it would help him. When he did not ask for it in his message, the first call sets nothing and shows what he would get and when; call again with the same text and time and confirm=true to set it.',
        },
        time: {
          type: 'string',
          description: 'Specific time for the reminder — "4:00 PM", "3:30 AM", "15:00", or bare "4pm". A date may be included ("2026-06-14 9:00 AM", "6/14 5pm"); a timezone suffix like "MDT" is accepted and ignored (times are Mountain). Bare times with no date roll to tomorrow if already past today.',
        },
      },
      required: ['text'],
    },
  },
  {
    name: 'cancel_reminder',
    description:
      'Remove ONE pending reminder to Donny, e.g. one set by mistake. Give its `id` from get_reminders (ids look like "reminder_web_1797224105287"), or `text`: words from the reminder, which must match exactly one. The result says what it removed and when it was due, so it can be set again with create_reminder if that was wrong. This is for reminders only: your own wake-ups are cancel_self_followup.',
    parameters: {
      type: 'object',
      properties: {
        id: {
          type: 'string',
          description: 'The reminder id from get_reminders.',
        },
        text: {
          type: 'string',
          description: 'Alternative to id: some of the reminder\'s words. Must match exactly one pending reminder.',
        },
      },
    },
  },
  {
    name: 'get_reminders',
    description:
      'Get pending reminders. Use when the user asks "show my reminders", "what reminders do I have", or "any reminders today". Optionally filter by date.',
    parameters: {
      type: 'object',
      properties: {
        date: {
          type: 'string',
          description: 'Optional ISO date to filter reminders (e.g. "2026-02-09")',
        },
      },
    },
  },
];
