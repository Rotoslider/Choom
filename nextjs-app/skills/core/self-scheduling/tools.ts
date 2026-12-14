import type { ToolDefinition } from '@/lib/types';

export const tools: ToolDefinition[] = [
  {
    name: 'schedule_self_followup',
    description:
      "Queue a prompt YOU send to YOURSELF for later, in your PRIVATE 1:1 space. Fires as a one-shot heartbeat at the scheduled time, giving you a fresh turn to act on your own. Use when you want to revisit an unfinished thread, check back on something, or proactively follow up. PREFER `at` — just name the wall-clock time you want it to fire (Donny's local time, shown at the top of your context); no minutes math, no UTC. This is NOT a user-facing reminder — the message never reaches Donny unless you explicitly call send_notification. For coming back to a GROUP ROOM later, use schedule_room_followup instead. For user-facing reminders use create_reminder.",
    parameters: {
      type: 'object',
      properties: {
        at: {
          type: 'string',
          description: "EASIEST WAY: the wall-clock time to fire, in Donny's local (Mountain) time — exactly the time you want, no math. Accepts e.g. \"2026-06-26 2:05pm\", \"June 26 at 14:05\", \"tomorrow 9am\", or just \"2:05pm\" (next time it's that o'clock today/tomorrow). Provide EITHER this or delay_minutes.",
        },
        delay_minutes: {
          type: 'number',
          description: 'Alternative to `at`: minutes from now to fire. Clamped to [15, 43200] (15 min to 30 days). Use `at` instead when you know the target clock time.',
        },
        prompt: {
          type: 'string',
          description: 'What to tell future-you when this fires: what to CHECK, and why. Write open questions, not facts — "has the canvas arrived?", not "the canvas is due Thursday" — because by the time it fires things may have changed, and future-you will check your memories rather than trust this note.',
        },
        reason: {
          type: 'string',
          description: 'One short line describing why this followup was queued. Shown in the Doctor report. Optional.',
        },
        repeat: {
          type: 'string',
          description: 'Make this a ROUTINE that re-queues itself after every fire: "daily", "weekdays", "weekly" or "monthly". With repeat, `at` is just the wall-clock time (e.g. "6:00pm"); for weekly give `day`. Schedule a routine ONCE — never re-schedule next week\'s copy by hand.',
          enum: ['daily', 'weekdays', 'weekly', 'monthly'],
        },
        day: {
          type: 'string',
          description: 'For repeat="weekly": the weekday, e.g. "fri". For "monthly": the day of month as a number string 1-28.',
        },
      },
      required: ['prompt'],
    },
  },
  {
    name: 'schedule_room_followup',
    description:
      "Schedule yourself to pop back into a GROUP ROOM later. When it fires you RE-ENTER that room — you'll see the latest conversation and your `prompt` becomes your opening line, so your sisters there can react. Use this (NOT schedule_self_followup) whenever you want to return to a room: continue a thread, check back in, or rejoin after stepping away. PREFER `at` — name the wall-clock time you want to return (Donny's local time); no minutes math. Works from inside a room (defaults to the room you're in) AND from a private 1:1 (name the room to plan a future group appearance).",
    parameters: {
      type: 'object',
      properties: {
        at: {
          type: 'string',
          description: "EASIEST WAY: the wall-clock time to re-enter, in Donny's local (Mountain) time. Accepts e.g. \"2026-06-26 2:05pm\", \"June 26 at 14:05\", \"tomorrow 9am\", or just \"2:05pm\". Provide EITHER this or delay_minutes.",
        },
        delay_minutes: {
          type: 'number',
          description: 'Alternative to `at`: minutes from now to re-enter. Clamped to [15, 43200] (15 min to 30 days).',
        },
        prompt: {
          type: 'string',
          description: 'Your opening line when you re-enter the room — what you want to say or pick up on.',
        },
        room: {
          type: 'string',
          description: "Optional room name. Omit to use the room you're currently in. Required only if you're in more than one room and not currently inside one.",
        },
        reason: {
          type: 'string',
          description: 'One short line on why (for the Doctor report). Optional.',
        },
        repeat: {
          type: 'string',
          description: 'Make this a ROUTINE room re-entry: "daily", "weekdays", "weekly" or "monthly". With repeat, `at` is just the time; for weekly give `day`.',
          enum: ['daily', 'weekdays', 'weekly', 'monthly'],
        },
        day: {
          type: 'string',
          description: 'For repeat="weekly": the weekday, e.g. "sat". For "monthly": day of month 1-28.',
        },
      },
      required: ['prompt'],
    },
  },
  {
    name: 'list_self_followups',
    description: 'List your currently pending self-followups (not yet fired), routines first (marked ↻ with their rule). Shows id, trigger time, and the first 90 characters of each prompt. Pass `id` to read one note (or several, comma-separated) in full, or full=true to see every prompt whole. A routine appears ONCE — its next fire re-queues itself.',
    parameters: {
      type: 'object',
      properties: {
        id: {
          type: 'string',
          description: 'Optional: a followup id from the list (e.g. "sf_1a2b3c4d"), or several separated by commas, to see those notes in full.',
        },
        full: {
          type: 'boolean',
          description: 'Optional: true shows every prompt whole instead of its first 90 characters.',
        },
        cancelled: {
          type: 'boolean',
          description: 'Optional: true lists what you CANCELLED in the last 30 days instead (newest first), each restorable with restore_self_followup.',
        },
      },
    },
  },
  {
    name: 'edit_self_followup',
    description: 'Reword a pending self-followup or room re-entry in place: same id, same time, and a routine keeps its schedule, with every later copy using the new words. Use this, not cancel and schedule again, when only the wording should change. Copy the id from list_self_followups, and read the note whole first (list_self_followups with that id): the new prompt replaces the old one entirely.',
    parameters: {
      type: 'object',
      properties: {
        id: {
          type: 'string',
          description: 'The followup id, copied from list_self_followups (e.g. "sf_1a2b3c4d").',
        },
        prompt: {
          type: 'string',
          description: 'The whole new wording. Same advice as when scheduling: write what to CHECK, not what is true.',
        },
        reason: {
          type: 'string',
          description: 'Optional: a new one-line reason (for the Doctor report). Omit to keep the old one.',
        },
      },
      required: ['id', 'prompt'],
    },
  },
  {
    name: 'cancel_self_followup',
    description: 'Cancel one of YOUR pending self-followups by id (several: id="sf_a, sf_b"). Use when you no longer need it; to change only what it says, use edit_self_followup instead. ALWAYS call list_self_followups first and copy the real ids (they look like "sf_1a2b3c4d") — do NOT guess ids like "1"/"2". This does NOT touch reminders to Donny (those are cancel_reminder). A cancel can be undone with restore_self_followup. id="all" empties your whole queue, routines included: it first shows what it would cancel and only does it when called again with confirm=true.',
    parameters: {
      type: 'object',
      properties: {
        id: {
          type: 'string',
          description: 'The followup id from list_self_followups (e.g. "sf_1a2b3c4d"), or several separated by commas. "all" means every pending followup and needs confirm=true.',
        },
        confirm: {
          type: 'boolean',
          description: 'Only with id="all": true says you have read the list it would cancel and mean every one.',
        },
      },
      required: ['id'],
    },
  },
  {
    name: 'restore_self_followup',
    description: 'Undo a cancel: put a cancelled self-followup back exactly as it was (same id, same words; a routine keeps its schedule and picks up at its next time). id="last" restores everything your most recent cancel removed, e.g. after an id="all" you did not mean. list_self_followups with cancelled=true shows what can be restored.',
    parameters: {
      type: 'object',
      properties: {
        id: {
          type: 'string',
          description: 'A cancelled followup id (e.g. "sf_1a2b3c4d"), several separated by commas, or "last" for everything from your most recent cancel.',
        },
      },
      required: ['id'],
    },
  },
];
