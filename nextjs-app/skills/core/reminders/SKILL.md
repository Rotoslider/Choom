---
name: reminders
description: Creates and retrieves timed reminders delivered via Signal message. Supports specific times (12h/24h format) or relative minutes.
version: 1.0.0
author: system
tools:
  - create_reminder
  - get_reminders
dependencies: []
---

# Reminders

## When to Use
- "Remind me in X minutes" → `create_reminder` with minutes_from_now
- "Remind me at 3pm" → `create_reminder` with time "3:00 PM"
- "Show my reminders" → `get_reminders`
- Reminders for specific date → `get_reminders` with date param

## Setting one on your own
- You may set a reminder for Donny without being asked, when it would help him (a pill, a heater, an appointment). He likes that.
- When his message did not ask for it, the first `create_reminder` call sets nothing: it shows the text and the time he would get it. If that is right, call again with the same text and time and `confirm: true`. If he asked ("remind me…"), it is set at once.
- Always give a time (`time` or `minutes_from_now`). With neither, it would go in 30 minutes.

## Important
- Time format: "4:00 PM", "3:30 AM", or "15:00" (with colon)
- Bare times accepted: "4pm", "4 PM"
- If time is in the past today, schedules for next day
- Duplicate detection: similar text + time within ±30 min blocked
- Delivered via Signal message
