"""
Scheduler Service
Handles heartbeats, cron jobs, and scheduled tasks
"""
import glob
import json
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from typing import Callable, Optional, Dict, Any, List
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
import requests

import config
from paths import APP_ROOT, MEMORY_DATA_DIR, WORKSPACE_ROOT
from signal_handler import get_signal_handler
from choom_client import get_choom_client, get_tts_client, tts_client_for
from tts_text import strip_markup_for_tts
from google_client import get_google_client
import backup_crypto

# Where the Choom TTS services keep the voice clips they clone (voices, voices-prepared,
# voices-drama3: launchd/install-launchd.sh); backed up with the daily backup.
VOICES_ROOT = os.path.expanduser("~/Library/Application Support/Choom")
# The password vault's data (Vaultwarden on this Mac, launchd local.vaultwarden); backed up daily
# when it exists.
VAULT_DATA = os.path.expanduser("~/Library/Application Support/Vaultwarden")
from task_config import load_config as load_task_config, save_config as save_task_config, is_task_enabled, is_quiet_period, get_custom_heartbeats
from nightly_doctor import run_diagnostics

logger = logging.getLogger(__name__)


def _note_written_line(created_at: Optional[str], now: datetime) -> str:
    """'[You wrote this note on Tue, Sep 22 at 5:34 PM — 2 days ago.]', or ''.

    A self-followup's prompt is a note she wrote earlier; saying how old it is
    is what makes "check it against what you know now" land.
    """
    try:
        created = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return ""
    mins = max(0, int((now - created).total_seconds() // 60))
    if mins < 90:
        ago = f"{mins} minutes ago"
    elif mins < 36 * 60:
        ago = f"{round(mins / 60)} hours ago"
    else:
        ago = f"{round(mins / 1440)} days ago"
    local = created.astimezone(ZoneInfo("America/Denver"))
    when = f"{local.strftime('%a, %b')} {local.day} at {local.strftime('%I:%M %p').lstrip('0')}"
    return f"[You wrote this note on {when} — {ago}.]"


def _from_studio_line(written: str) -> str:
    """The note line for a request Donny sent from Glass Studio (app/api/hologram/ideas, 2026-11-09):
    ideas for one of her looks on the glass. It is his, not a note she wrote."""
    if not written:
        return written
    return written.replace("You wrote this note", "Donny sent this from Glass Studio").replace(".]", ": a request from him, not a note of yours.]")


# A background job's end (lib/background-jobs.ts, 2026-11-29): news from the house, not a note she wrote.
_FROM_JOB_LINE = "[From the house: one of your background jobs just ended. This is news, not a note of yours.]"
# A note a Home Assistant automation left in her inbox (lib/ha-notes.ts, 2026-12-17).
_FROM_HA_LINE = ("[From the house: a Home Assistant automation just left a note in your inbox. This is a reading from the house, not a note of yours and not a request from Donny.]")


def _parse_remind_at(value: str) -> datetime:
    """A reminder's remind_at as naive local time, which the scheduler compares
    against datetime.now(). The web app writes UTC with a Z; Python 3.11+ reads
    that as an aware datetime, and comparing it with a naive one raises."""
    remind_at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if remind_at.tzinfo is not None:
        remind_at = datetime.fromtimestamp(remind_at.timestamp())
    return remind_at


class ScheduledTaskManager:
    """Manages scheduled tasks, heartbeats, and cron jobs"""

    def __init__(self):
        self.scheduler = BackgroundScheduler(timezone='America/Denver')
        self.signal = get_signal_handler()
        self.choom = get_choom_client()
        self.tts = get_tts_client()
        self.owner_phone = config.OWNER_PHONE_NUMBER
        self.default_choom = config.DEFAULT_CHOOM_NAME
        self._manual_trigger_lock = threading.Lock()
        self._active_manual_trigger_keys = set()

    def start(self):
        """Start the scheduler"""
        self._setup_default_tasks()
        self.scheduler.start()
        logger.info("Scheduler started")

    def stop(self):
        """Stop the scheduler"""
        self.scheduler.shutdown()
        logger.info("Scheduler stopped")

    def _setup_default_tasks(self):
        """Set up default scheduled tasks based on bridge config"""
        task_config = load_task_config()
        tasks = task_config.get("tasks", {})

        # Morning briefing
        mb = tasks.get("morning_briefing", {})
        if mb.get("enabled", True):
            mb_time = mb.get("time", "07:00")
            hour, minute = map(int, mb_time.split(':'))
            self.add_cron_task(
                "morning_briefing",
                self._morning_briefing,
                hour=hour,
                minute=minute
            )

        # Weather checks
        for time_str in config.WEATHER_CHECK_TIMES:
            task_id = f"weather_check_{time_str}"
            wc = tasks.get(task_id, {})
            if wc.get("enabled", True):
                t = wc.get("time", time_str)
                hour, minute = map(int, t.split(':'))
                self.add_cron_task(
                    task_id,
                    self._weather_check,
                    hour=hour,
                    minute=minute
                )

        # Aurora forecast checks
        for time_str in config.AURORA_CHECK_TIMES:
            task_id = f"aurora_check_{time_str}"
            ac = tasks.get(task_id, {})
            if ac.get("enabled", True):
                t = ac.get("time", time_str)
                hour, minute = map(int, t.split(':'))
                self.add_cron_task(
                    task_id,
                    self._aurora_check,
                    hour=hour,
                    minute=minute
                )

        # System health check
        sh = tasks.get("system_health", {})
        if sh.get("enabled", True):
            interval = sh.get("interval_minutes", config.SYSTEM_HEALTH_INTERVAL)
            self.add_interval_task(
                "system_health",
                self._system_health_check,
                minutes=interval
            )

        # Daily database backup to Google Drive
        db_backup = tasks.get("db_backup", {})
        if db_backup.get("enabled", True):
            backup_time = db_backup.get("time", "03:00")
            hour, minute = map(int, backup_time.split(':'))
            self.add_cron_task(
                "db_backup",
                self._backup_databases,
                hour=hour,
                minute=minute
            )

        # Nightly doctor — diagnostic analysis of execution traces
        nd = tasks.get("nightly_doctor", {})
        if nd.get("enabled", True):
            nd_time = nd.get("time", "22:00")
            hour, minute = map(int, nd_time.split(':'))
            self.add_cron_task(
                "nightly_doctor",
                self._nightly_doctor,
                hour=hour,
                minute=minute
            )

        # Goal review — Aloy reviews goals and delegates tasks
        gr = tasks.get("goal_review", {})
        if gr.get("enabled", False):
            gr_time = gr.get("time", "09:00")
            hour, minute = map(int, gr_time.split(':'))
            self.add_cron_task(
                "goal_review",
                self._goal_review,
                hour=hour,
                minute=minute
            )

        # YouTube Music download
        yt_dl = tasks.get("yt_download", {})
        if yt_dl.get("enabled", False):
            yt_time = yt_dl.get("time", "04:00")
            hour, minute = map(int, yt_time.split(':'))
            self.add_cron_task(
                "yt_download",
                self._yt_download,
                hour=hour,
                minute=minute
            )

        # Weekly selfie backup (Sundays)
        sb = tasks.get("selfie_backup", {})
        if sb.get("enabled", False):
            sb_time = sb.get("time", "04:00")
            hour, minute = map(int, sb_time.split(':'))
            self.add_cron_task(
                "selfie_backup",
                self._backup_selfies,
                day_of_week='sun',
                hour=hour,
                minute=minute
            )

        # Restore pending reminders from config
        self._restore_reminders()

        # Poll for web-created reminders every 60 seconds
        self.add_interval_task(
            "check_new_reminders",
            self._check_new_reminders,
            seconds=60
        )

        # Poll for queued notifications every 15 seconds
        self.add_interval_task(
            "check_notifications",
            self._check_notifications,
            seconds=15
        )

        # Set up custom heartbeats
        self._setup_custom_heartbeats()

        # Poll for custom heartbeat config changes every 60 seconds
        self.add_interval_task(
            "reload_custom_heartbeats",
            self._reload_custom_heartbeats,
            seconds=60
        )

        # Set up skill-based automations
        self._setup_automations()

        # Poll for automation config changes every 60 seconds
        self.add_interval_task(
            "reload_automations",
            self._reload_automations,
            seconds=60
        )

        # Reload cron task schedules from config every 60 seconds
        self.add_interval_task(
            "reload_cron_tasks",
            self._reload_cron_tasks,
            seconds=60
        )

        # Signal account keepalive — refresh account with Signal's servers
        # every 6 hours to prevent "open Signal on your phone" warning.
        # Uses updateAccount (not sendSyncRequest) to actually reset the
        # server-side inactivity timer. Signal expires after ~30 days idle.
        self.add_interval_task(
            "signal_account_keepalive",
            self._signal_account_keepalive,
            hours=6
        )

        # Check GitHub daily for a newer signal-cli release and notify the owner.
        # NOTIFY-ONLY — never auto-applies. The owner reads release notes/issues
        # first, then runs upgrade-signal-cli.sh manually. 09:00 avoids quiet hours.
        self.add_cron_task(
            "signal_cli_update_check",
            self._check_signal_cli_update,
            hour=9,
            minute=0
        )

        # Poll for manual triggers from the web GUI (every 10s)
        self.add_interval_task('trigger_poll', self._check_triggers, seconds=10)

        # Poll the self-followup queue (Chooms scheduling their own next tick)
        self.add_interval_task('self_followup_poll', self._check_self_followups, seconds=60)

        logger.info("Default scheduled tasks configured from bridge config")

    def add_cron_task(self, task_id: str, func: Callable, **cron_kwargs):
        """Add a cron-scheduled task"""
        self.scheduler.add_job(
            func,
            CronTrigger(**cron_kwargs),
            id=task_id,
            replace_existing=True
        )
        logger.info(f"Added cron task: {task_id}")

    def add_interval_task(self, task_id: str, func: Callable, **interval_kwargs):
        """Add an interval-scheduled task"""
        self.scheduler.add_job(
            func,
            IntervalTrigger(**interval_kwargs),
            id=task_id,
            replace_existing=True
        )
        logger.info(f"Added interval task: {task_id}")

    def add_one_time_task(self, task_id: str, func: Callable, run_at: datetime):
        """Add a one-time task"""
        self.scheduler.add_job(
            func,
            'date',
            run_date=run_at,
            id=task_id,
            replace_existing=True
        )
        logger.info(f"Added one-time task: {task_id} at {run_at}")

    def remove_task(self, task_id: str):
        """Remove a scheduled task"""
        try:
            self.scheduler.remove_job(task_id)
            logger.info(f"Removed task: {task_id}")
        except Exception as e:
            logger.warning(f"Failed to remove task {task_id}: {e}")

    def send_message_to_owner(self, message: str, include_audio: bool = True, choom_name: str = None):
        """
        Send a message to the owner via Signal

        Args:
            message: Text message to send
            include_audio: Whether to also send as voice note
            choom_name: Optional Choom name to attribute message to
        """
        try:
            attachments = []

            # Get the Choom's voice_id (and her own TTS provider) if available
            voice_id = "sophie"  # default
            choom = self.choom.get_choom_by_name(choom_name) if choom_name else None
            if choom and choom.voice_id:
                voice_id = choom.voice_id

            # Generate audio if requested
            if include_audio and message:
                tts_text = strip_markup_for_tts(message)

                audio_path = f"{config.TEMP_AUDIO_PATH}/scheduled_{datetime.now().strftime('%Y%m%d_%H%M%S')}.wav"
                made = tts_client_for(choom).synthesize(tts_text, voice=voice_id, output_path=audio_path)
                if made:
                    attachments.append(made)  # the .m4a it became (compress_voice_note)

            # Format message with Choom attribution
            if choom_name:
                formatted_message = f"[{choom_name}]\n\n{message}"
            else:
                formatted_message = message

            # Send via Signal
            self.signal.send_message(
                self.owner_phone,
                formatted_message,
                attachments=attachments if attachments else None
            )

            logger.info(f"Sent scheduled message to owner")

        except Exception as e:
            logger.error(f"Failed to send scheduled message: {e}")

    def _restore_reminders(self):
        """Restore pending reminders from bridge-config.json after restart"""
        from task_config import get_reminders, remove_reminder
        reminders = get_reminders()
        now = datetime.now()
        restored = 0

        for r in reminders:
            try:
                remind_at = _parse_remind_at(r["remind_at"])
                if remind_at <= now:
                    # Expired while bridge was down — fire immediately
                    self.send_message_to_owner(
                        f"Reminder (delayed): {r['text']}",
                        include_audio=True,
                        choom_name=config.DEFAULT_CHOOM_NAME
                    )
                    remove_reminder(r["id"])
                else:
                    # Re-schedule
                    task_id = r["id"]
                    reminder_text = r["text"]

                    def send_reminder(tid=task_id, txt=reminder_text):
                        self.send_message_to_owner(
                            f"Reminder: {txt}",
                            include_audio=True,
                            choom_name=config.DEFAULT_CHOOM_NAME
                        )
                        remove_reminder(tid)

                    self.add_one_time_task(task_id, send_reminder, remind_at)
                    restored += 1
            except Exception as e:
                # Kept, not removed: _check_new_reminders tries it again. Removing
                # it here once deleted a birthday reminder on a plain restart.
                logger.warning(f"Failed to restore reminder {r.get('id')}: {e}")

        if restored:
            logger.info(f"Restored {restored} pending reminders from config")

    def _check_new_reminders(self):
        """Poll for web-created reminders and schedule them"""
        from task_config import get_reminders, remove_reminder
        reminders = get_reminders()
        now = datetime.now()

        for r in reminders:
            task_id = r.get("id", "")
            if not task_id:
                continue

            # Skip if already scheduled
            try:
                existing = self.scheduler.get_job(task_id)
                if existing:
                    continue
            except Exception:
                pass

            try:
                remind_at = _parse_remind_at(r["remind_at"])

                if remind_at <= now:
                    # Past due — fire immediately
                    logger.info(f"Firing past-due web reminder: {task_id}")
                    self.send_message_to_owner(
                        f"Reminder: {r['text']}",
                        include_audio=True,
                        choom_name=config.DEFAULT_CHOOM_NAME
                    )
                    remove_reminder(task_id)
                else:
                    # Schedule for the future
                    reminder_text = r["text"]

                    def send_reminder(tid=task_id, txt=reminder_text):
                        self.send_message_to_owner(
                            f"Reminder: {txt}",
                            include_audio=True,
                            choom_name=config.DEFAULT_CHOOM_NAME
                        )
                        remove_reminder(tid)

                    self.add_one_time_task(task_id, send_reminder, remind_at)
                    logger.info(f"Scheduled web reminder: {task_id} at {remind_at}")
            except Exception as e:
                logger.warning(f"Failed to process web reminder {task_id}: {e}")

    def _check_notifications(self):
        """Poll for queued notifications from the web app and deliver via Signal.
        NOTE: Notifications are user-initiated (via LLM tool call), so they are
        delivered regardless of quiet period. Quiet period only suppresses
        heartbeats and system alerts."""
        try:
            base_url = config.CHOOM_BASE_URL if hasattr(config, 'CHOOM_BASE_URL') else 'http://localhost:3000'
            res = requests.get(f"{base_url}/api/notifications", timeout=5)
            if res.status_code != 200:
                return

            notifications = res.json()
            if not notifications:
                return

            delivered_ids = []
            for notif in notifications:
                try:
                    choom_id = notif.get("choomId", "")
                    message = notif.get("message", "")
                    include_audio = notif.get("includeAudio", True)
                    # `or []`: the API copies the row, so a message without files comes with
                    # "filePaths": null, and len() of it in the log line below made every delivery
                    # log "Failed to deliver" after it had been sent and marked (2026-10-30).
                    images = notif.get("images") or []  # Resolved by API: [{id, url}]
                    file_paths = notif.get("filePaths") or []  # Absolute workspace paths

                    if not message and not images and not file_paths:
                        delivered_ids.append(notif["id"])
                        continue

                    # Try to get choom name for attribution
                    choom_name = self.default_choom
                    try:
                        choom_data = self.choom.get_choom_by_id(choom_id)
                        if choom_data and hasattr(choom_data, 'name'):
                            choom_name = choom_data.name
                    except Exception:
                        pass

                    # Split workspace file_paths: images go inline (Signal renders
                    # them well), non-images get deferred to the pending store so
                    # the owner can pull them on demand instead of getting every
                    # markdown/PDF/code file pushed to their phone.
                    image_files, deferred_files = self._split_files_for_delivery(file_paths)

                    final_message = message or ""
                    if deferred_files:
                        try:
                            from pending_files import add_batch
                            label = (message[:60] if message else "").strip()
                            add_batch(choom_name, deferred_files, label=label)
                            n = len(deferred_files)
                            noun = "file" if n == 1 else "files"
                            hint = (
                                f"\n\n📎 {n} {noun} ready — reply "
                                f"\"show me the files\" to receive."
                            )
                            final_message = (final_message + hint) if final_message else hint.lstrip()
                        except Exception as e:
                            # If queueing fails, fall back to pushing them so
                            # the user doesn't lose access entirely.
                            logger.error(f"pending_files queue failed, pushing inline: {e}")
                            image_files = list(file_paths)

                    # Send text + audio first
                    if final_message:
                        self.send_message_to_owner(
                            final_message,
                            include_audio=include_audio,
                            choom_name=choom_name
                        )

                    # Send attached images via Signal
                    if images:
                        self._send_notification_images(images, choom_name)

                    # Send image file_paths inline (deferred files are queued, not sent)
                    if image_files:
                        self._send_notification_files(image_files, choom_name)

                    delivered_ids.append(notif["id"])
                    logger.info(f"Delivered notification {notif['id']}: {message[:50]}... (images: {len(images)}, files: {len(file_paths)})")

                except Exception as e:
                    logger.warning(f"Failed to deliver notification {notif.get('id')}: {e}")

            # Mark as delivered
            if delivered_ids:
                try:
                    requests.delete(
                        f"{base_url}/api/notifications",
                        json={"ids": delivered_ids},
                        timeout=5
                    )
                except Exception as e:
                    logger.warning(f"Failed to mark notifications delivered: {e}")

        except Exception as e:
            # Don't spam logs on connection errors
            if "Connection refused" not in str(e):
                logger.warning(f"Notification check failed: {e}")

    def _send_notification_images(self, images: list, choom_name: str = None):
        """Decode and send notification images via Signal.

        Args:
            images: List of {id, url} dicts where url is base64 data URI
            choom_name: Choom name for logging
        """
        import base64
        import time

        for i, img in enumerate(images):
            img_url = img.get("url", "")
            if not img_url or not img_url.startswith("data:image"):
                logger.warning(f"Notification image {i}: unexpected format, skipping")
                continue

            try:
                base64_data = img_url.split(",")[1] if "," in img_url else img_url
                decoded = base64.b64decode(base64_data)
                img_path = f"{config.TEMP_IMAGE_PATH}/notif_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{i}.png"

                with open(img_path, "wb") as f:
                    f.write(decoded)

                time.sleep(1)  # Small delay between messages for signal-cli
                self.signal.send_message(
                    self.owner_phone,
                    "",  # Empty message — just the image
                    attachments=[img_path]
                )
                logger.info(f"Sent notification image {i} ({len(decoded)} bytes) for {choom_name}")

                # Clean up temp file
                try:
                    import os
                    os.remove(img_path)
                except Exception:
                    pass

            except Exception as e:
                logger.error(f"Failed to send notification image {i}: {e}")

    # Image extensions that we keep on the inline-push path (Signal renders
     # these as thumbnails). Everything else is deferred to pending_files.
    _IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}

    def _split_files_for_delivery(self, file_paths: list):
        """Partition workspace file paths into (image_files, deferred_files).
        Images get pushed inline; everything else is queued for pull-on-demand."""
        images, deferred = [], []
        for fp in file_paths or []:
            if not isinstance(fp, str) or not fp.strip():
                continue
            ext = os.path.splitext(fp)[1].lower()
            if ext in self._IMAGE_EXTS:
                images.append(fp)
            else:
                deferred.append(fp)
        return images, deferred

    def _send_notification_files(self, file_paths: list, choom_name: str = None):
        """Send workspace file attachments via Signal.

        Args:
            file_paths: List of absolute file paths (validated by API at creation time)
            choom_name: Choom name for logging
        """
        import time

        for i, fpath in enumerate(file_paths):
            if not isinstance(fpath, str) or not fpath.strip():
                continue

            if not os.path.exists(fpath):
                logger.warning(f"Notification file {i} not found: {fpath}")
                continue

            try:
                file_size = os.path.getsize(fpath)
                file_name = os.path.basename(fpath)
                time.sleep(1)  # Small delay between messages for signal-cli
                self.signal.send_message(
                    self.owner_phone,
                    "",  # Empty message — just the file
                    attachments=[fpath]
                )
                logger.info(f"Sent notification file: {file_name} ({file_size:,} bytes) for {choom_name}")
            except Exception as e:
                logger.error(f"Failed to send notification file {i} ({fpath}): {e}")

    # =========================================================================
    # Default Task Implementations
    # =========================================================================

    def _morning_briefing(self):
        """Send morning briefing with calendar, tasks, and reminders"""
        logger.info("Running morning briefing")

        try:
            # Fetch REAL weather data + forecast BEFORE sending to LLM
            weather_text = "Weather data unavailable."
            forecast_text = "Forecast unavailable."
            try:
                weather_data = self.choom.get_weather(forecast=True)
                weather = weather_data.get('weather', {})
                if weather:
                    temp = weather.get('temperature', 'N/A')
                    desc = weather.get('description', 'N/A')
                    wind = weather.get('windSpeed', 'N/A')
                    humidity = weather.get('humidity', 'N/A')
                    feels_like = weather.get('feelsLike', 'N/A')
                    location = weather.get('location', 'your area')
                    weather_text = f"Location: {location}. Conditions: {desc}, Temperature: {temp}°F (feels like {feels_like}°F), Wind: {wind} mph, Humidity: {humidity}%."
                fc = weather_data.get('forecastFormatted')
                if fc:
                    forecast_text = fc
            except Exception as e:
                logger.warning(f"Could not fetch weather for briefing: {e}")

            # Fetch REAL calendar events BEFORE sending to LLM
            calendar_text = "No events on the calendar today."
            try:
                google = get_google_client()
                events = google.get_todays_events()
                if events:
                    event_lines = []
                    for e in events:
                        start = e.get('start', '')
                        summary = e.get('summary', 'Untitled')
                        event_lines.append(f"- {summary} ({start})" if start else f"- {summary}")
                    calendar_text = "Today's events:\n" + "\n".join(event_lines)
            except Exception as e:
                logger.warning(f"Could not fetch calendar: {e}")

            # Fetch today's reminders
            reminders_text = "No reminders set for today."
            try:
                from task_config import get_reminders
                reminders = get_reminders()
                today = datetime.now().strftime('%Y-%m-%d')
                today_reminders = [r for r in reminders if r.get('remind_at', '').startswith(today)]
                if today_reminders:
                    reminder_lines = []
                    for r in today_reminders:
                        try:
                            t = datetime.fromisoformat(r['remind_at'].replace('Z', '+00:00'))
                            time_str = t.strftime('%I:%M %p')
                        except Exception:
                            time_str = 'sometime today'
                        reminder_lines.append(f"- {r['text']} ({time_str})")
                    reminders_text = "Today's reminders:\n" + "\n".join(reminder_lines)
            except Exception as e:
                logger.warning(f"Could not fetch reminders for briefing: {e}")

            # Fetch goals from memory server
            goals_text = ""
            try:
                import requests as req_lib
                memory_endpoint = config.MEMORY_ENDPOINT
                # Owner's Second Brain: brain-dumps (tag "second-brain") plus any
                # goal-tagged memories (singular/plural). These are the owner's
                # tasks/goals — searched globally (no companion_id) so every Choom's
                # briefing/review sees them regardless of who captured them.
                goal_res = req_lib.post(f"{memory_endpoint}/memory/search_by_tags", json={
                    "tags": "second-brain,goal,goals",
                    "limit": 20,
                }, timeout=10)
                if goal_res.ok:
                    goal_data = goal_res.json()
                    goals = goal_data.get("data", [])
                    if goals:
                        goal_lines = []
                        for g in goals:
                            title = g.get("title", "")
                            content = g.get("content", "")
                            tags = g.get("tags", [])
                            if isinstance(tags, list):
                                tags = [t for t in tags if t.lower() != "goal"]
                            area = f"[{', '.join(tags)}] " if tags else ""
                            # Use title if available, otherwise first line of content
                            display = title or content.split('\n')[0][:80]
                            goal_lines.append(f"- {area}{display}")
                        goals_text = "\n\nActive Goals:\n" + "\n".join(goal_lines)
                        logger.info(f"Included {len(goals)} goals in morning briefing")
            except Exception as e:
                logger.warning(f"Could not fetch goals for briefing: {e}")

            # Fetch the last 24h of inbox email so the briefing can flag deliveries,
            # bills, appointments, or anything time-sensitive (and skip promos). We
            # only pass sender + subject — no bodies — to keep the prompt tight and
            # avoid leaking content into TTS. Gmail's `newer_than:1d` = last 24 hours.
            email_text = "No new email in the last 24 hours."
            try:
                google_em = get_google_client()
                recent_emails = google_em.list_emails(max_results=15, query='newer_than:1d')
                if recent_emails:
                    email_lines = []
                    for m in recent_emails[:12]:
                        raw_from = (m.get('from') or '').strip()
                        # "Name <addr>" → Name; bare address stays as-is.
                        sender = raw_from.split('<')[0].strip().strip('"') or raw_from or 'Unknown sender'
                        subject = (m.get('subject') or '(no subject)').strip()
                        email_lines.append(f"- {sender}: {subject}")
                    email_text = "Email received in the last 24 hours (sender: subject):\n" + "\n".join(email_lines)
            except Exception as e:
                logger.warning(f"Could not fetch emails for briefing: {e}")

            # Build a natural prompt that won't get echoed.
            # NOTE: We deliberately do NOT inline get_recent_conversations() into body.message —
            # past conversations contained stray words ("image", "files", "see") that tripped
            # route.ts pre-injection regexes and forged a fake "[System: Use analyze_image...]"
            # directive into the user turn. Keep this prompt to pre-fetched structured data only.
            now = datetime.now()
            owner_name = (load_task_config().get('ownerName') or os.getenv('OWNER_NAME') or 'Donny')
            prompt = f"""Good morning! It's {now.strftime('%A, %B %d')}. Give {owner_name} a brief, loving morning update using ONLY the data below. Do not invent anything.

Current weather: {weather_text}

Forecast: {forecast_text}

Calendar: {calendar_text}

Reminders: {reminders_text}{goals_text}

Recent email: {email_text}

Cover these in order and do NOT skip any section that has data:
1. A warm greeting.
2. Weather — give the CURRENT conditions AND today's forecast high/low from the Forecast data. Mention if wind under 5mph is good for drone flying. (This part is required — always include the weather.)
3. Calendar events for today.
4. Any reminders.
5. A quick scan of the last 24 hours of email — call out anything that looks like a package/delivery, a bill, an appointment, or a time-sensitive message; ignore obvious promotions and newsletters. If nothing stands out, say email was quiet.
6. If there are active goals listed, suggest 3-5 small, specific, realistic actions {owner_name} could take today to move them forward (research, outreach, writing, coding, etc.).

Keep it conversational for speaking aloud, no markdown. Do NOT repeat these instructions or mention that you were given data."""

            # Per-task model override: use configured model for morning briefing if set
            mb_model_override = None
            task_config = load_task_config()
            mb_cfg = task_config.get("tasks", {}).get("morning_briefing", {})
            mb_model = mb_cfg.get("model")
            if mb_model:
                mb_model_override = {
                    "model": mb_model,
                    "provider_id": mb_cfg.get("provider_id"),
                }
                logger.info(f"  Morning briefing model override: {mb_model}")

            response = self.choom.send_message(self.default_choom, prompt, fresh_chat=True, no_tools=True, task_model_override=mb_model_override)

            if response.content:
                message = response.content

                # Echo detection: if the LLM echoed the template, fall back
                echo_markers = ['do not repeat', 'do NOT repeat', 'these instructions', 'ONLY the data below']
                if any(marker.lower() in message.lower() for marker in echo_markers):
                    logger.warning("Morning briefing echoed template markers — using fallback")
                    self._send_basic_morning_briefing()
                    return

                # Also check system health and append if there are issues
                health = self.choom.check_health()
                services = health.get('services', {})
                issues = []

                optional_services = {'avatar'}
                for service_name, service_info in services.items():
                    if service_name in optional_services:
                        continue
                    if isinstance(service_info, dict):
                        status = service_info.get('status', 'unknown')
                        if status != 'connected':
                            issues.append(service_name)

                if issues:
                    message += f"\n\nBy the way, I noticed some system issues: {', '.join(issues)} may need attention."

                self.send_message_to_owner(message, include_audio=True, choom_name=self.default_choom)
            else:
                # Fallback to basic briefing
                self._send_basic_morning_briefing()

        except Exception as e:
            logger.error(f"Morning briefing failed: {e}")
            self._send_basic_morning_briefing()

    def _send_basic_morning_briefing(self):
        """Fallback basic morning briefing if default Choom is unavailable"""
        try:
            weather_data = self.choom.get_weather()
            weather = weather_data.get('weather', {})

            now = datetime.now()
            owner_name = (load_task_config().get('ownerName') or os.getenv('OWNER_NAME') or 'Donny')
            parts = [f"Good morning, {owner_name}! It's {now.strftime('%A, %B %d')}."]

            if weather:
                temp = weather.get('temperature', 'N/A')
                desc = weather.get('description', 'N/A')
                wind = weather.get('windSpeed', 'N/A')
                parts.append(f"Today's weather: {desc}, {temp} degrees, wind at {wind} miles per hour.")

                if isinstance(wind, (int, float)):
                    if wind < 5:
                        parts.append("Good conditions for drone flying today!")
                    else:
                        parts.append("Might be too windy for drones today.")

            briefing = " ".join(parts)
            self.send_message_to_owner(briefing, include_audio=True, choom_name=self.default_choom)

        except Exception as e:
            logger.error(f"Basic morning briefing also failed: {e}")

    def _goal_review(self):
        """Aloy reviews goals and autonomously delegates tasks to other Chooms"""
        logger.info("Running goal review")

        try:
            # Find the orchestrator Choom (Aloy by default, configurable)
            task_config = load_task_config()
            goal_cfg = task_config.get("tasks", {}).get("goal_review", {})
            orchestrator = goal_cfg.get("choom_name", "Aloy")

            # Check if the orchestrator Choom exists
            choom = self.choom.get_choom_by_name(orchestrator)
            if not choom:
                logger.warning(f"Goal review orchestrator '{orchestrator}' not found — skipping")
                return

            # Fetch goals from memory server
            import requests as req_lib
            memory_endpoint = config.MEMORY_ENDPOINT
            goal_res = req_lib.post(f"{memory_endpoint}/memory/search_by_tags", json={
                "tags": "second-brain,goal,goals",
                "limit": 20,
            }, timeout=10)

            if not goal_res.ok or not goal_res.json().get("data"):
                logger.info("No goals found in memory — skipping goal review")
                return

            goals = goal_res.json()["data"]

            # Filter out completed goals (tagged "completed", "done", or content indicates completion)
            completed_tags = {"completed", "done", "finished", "achieved"}
            active_goals = []
            for g in goals:
                tags = g.get("tags", [])
                if isinstance(tags, list):
                    tag_set = {t.lower() for t in tags}
                    if tag_set & completed_tags:
                        continue  # Skip completed goals
                active_goals.append(g)

            if not active_goals:
                logger.info("All goals are completed — skipping goal review")
                return

            # Fetch recent goal-progress memories to avoid re-delegating same work
            recent_progress = ""
            try:
                progress_res = req_lib.post(f"{memory_endpoint}/memory/search_by_tags", json={
                    "tags": "goal-progress",
                    "limit": 10,
                }, timeout=10)
                if progress_res.ok and progress_res.json().get("data"):
                    progress_entries = progress_res.json()["data"]
                    progress_lines = []
                    for p in progress_entries[:10]:
                        p_title = p.get("title", "")
                        p_content = p.get("content", "")
                        p_display = p_title or p_content.split('\n')[0][:150]
                        progress_lines.append(f"- {p_display}")
                    if progress_lines:
                        recent_progress = "\n## Recent Goal Progress (already done — do NOT repeat)\n" + "\n".join(progress_lines)
            except Exception as e:
                logger.warning(f"Failed to fetch recent goal progress: {e}")

            goal_lines = []
            for g in active_goals:
                title = g.get("title", "")
                content = g.get("content", "")
                tags = g.get("tags", [])
                importance = g.get("importance", 5)
                if isinstance(tags, list):
                    tags = [t for t in tags if t.lower() != "goal"]
                area = f"[{', '.join(tags)}] " if tags else ""
                display = title or content.split('\n')[0][:100]
                detail = content if content != title else ""
                goal_lines.append(f"- {area}{display} (importance: {importance}){': ' + detail[:150] if detail else ''}")

            goals_block = "\n".join(goal_lines)
            now = datetime.now()

            prompt = f"""It's {now.strftime('%A, %B %d at %I:%M %p')}. You are reviewing the owner's goals to see if there's anything you can work on autonomously right now.

## Active Goals (not yet completed)
{goals_block}
{recent_progress}

## Your Task
1. First, use search_memories to check what work has been done recently on these goals (search for "goal progress" or specific goal topics)
2. SKIP any goal that already has recent progress entries above — do NOT re-delegate the same research or task
3. Pick 1-3 NEW tasks that can be completed RIGHT NOW using available tools — prioritize by importance
4. For each task, decide the best approach:
   - **Research tasks** (finding information, papers, repos, contacts, resources) → delegate to Genesis
   - **Coding tasks** (writing scripts, building tools, analyzing data) → delegate to Anya
   - **Writing/analysis** (drafting documents, plans, outreach emails) → handle yourself
   - **Nothing actionable right now** → that's fine, just log that you reviewed and nothing needed attention
5. After completing or delegating tasks, use the remember tool to log what was done (tag: "goal-progress")
6. If a goal is fully completed, use remember to update it with tags including "completed" so it won't appear in future reviews

Be practical. Only work on things that can actually be accomplished with the tools available. Don't repeat work that was already done. Don't force work if nothing needs attention. Quality over quantity."""

            # Per-task model override for goal review
            gr_model_override = None
            gr_model = goal_cfg.get("model")
            if gr_model:
                gr_model_override = {
                    "model": gr_model,
                    "provider_id": goal_cfg.get("provider_id"),
                }
                logger.info(f"  Goal review model override: {gr_model}")

            # Send to orchestrator with tools enabled and higher iteration limit
            # Goal review involves delegation chains that need many iterations
            response = self.choom.send_message(orchestrator, prompt, fresh_chat=True, max_iterations=100, task_model_override=gr_model_override)

            if response.content:
                # Send a summary to the owner via Signal
                summary = response.content
                # Only notify if actual work was done (not just "nothing to do")
                nothing_phrases = ["nothing needs attention", "no tasks to work on", "nothing actionable", "no immediate tasks"]
                if not any(phrase in summary.lower() for phrase in nothing_phrases):
                    self.send_message_to_owner(
                        f"Goal review completed:\n\n{summary}",
                        include_audio=False,
                        choom_name=orchestrator
                    )
                    logger.info(f"Goal review completed with action taken — notified owner")
                else:
                    logger.info("Goal review completed — no action needed")
            else:
                logger.warning("Goal review returned empty response")

        except Exception as e:
            logger.error(f"Goal review failed: {e}")

    def _weather_check(self):
        """Periodic weather check"""
        logger.info("Running weather check")

        try:
            weather_data = self.choom.get_weather()
            weather = weather_data.get('weather', {})

            if weather:
                temp = weather.get('temperature', 'N/A')
                desc = weather.get('description', 'N/A')
                wind = weather.get('windSpeed', 'N/A')

                now = datetime.now()
                time_of_day = "morning" if now.hour < 12 else "afternoon" if now.hour < 17 else "evening"

                message = f"Weather update ({time_of_day}): {desc}, {temp}°F, wind {wind} mph"

                # Only send if there's notable weather
                # For now, always send - can add conditions later
                # self.send_message_to_owner(message, include_audio=False, choom_name=self.default_choom)

                logger.info(f"Weather check: {message}")
            else:
                logger.warning("Weather check: no data received")

        except Exception as e:
            logger.error(f"Weather check failed: {e}")

    def _aurora_check(self):
        """Check aurora forecast with NOAA images"""
        logger.info("Running aurora forecast check")

        try:
            import urllib.request
            import os
            from pathlib import Path

            # NOAA Space Weather Prediction Center images
            aurora_urls = {
                'forecast': 'https://services.swpc.noaa.gov/images/aurora-forecast-northern-hemisphere.jpg',
                'kp_index': 'https://services.swpc.noaa.gov/images/station-k-index.png',
            }

            # Download images
            temp_dir = Path(config.TEMP_IMAGE_PATH)
            temp_dir.mkdir(parents=True, exist_ok=True)
            attachments = []

            for name, url in aurora_urls.items():
                try:
                    img_path = temp_dir / f"aurora_{name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.{'jpg' if 'jpg' in url else 'png'}"
                    urllib.request.urlretrieve(url, str(img_path))
                    attachments.append(str(img_path))
                    logger.info(f"Downloaded aurora image: {name}")
                except Exception as e:
                    logger.warning(f"Failed to download {name}: {e}")

            # Build message
            now = datetime.now()
            time_of_day = "noon" if now.hour < 15 else "evening"

            message = f"Aurora forecast update ({time_of_day}):\n\n"
            message += "Attached: Northern hemisphere aurora forecast and Kp index.\n\n"
            message += "The forecast image shows predicted aurora visibility. "
            message += "Green/yellow areas have best viewing chances. "
            message += "Kp index of 5+ means possible visibility at lower latitudes."

            # Send with images
            if attachments:
                self.signal.send_message(
                    self.owner_phone,
                    f"[{self.default_choom}]\n\n{message}",
                    attachments=attachments
                )
                logger.info(f"Sent aurora update with {len(attachments)} images")

                # Generate audio summary
                audio_path = f"{config.TEMP_AUDIO_PATH}/aurora_{datetime.now().strftime('%Y%m%d_%H%M%S')}.wav"

                # Get Choom voice
                voice_id = "sophie"
                choom = self.choom.get_choom_by_name(self.default_choom)
                if choom and choom.voice_id:
                    voice_id = choom.voice_id

                tts_message = f"Aurora forecast update. I've sent you the current northern hemisphere forecast and Kp index images. Check them to see if there's any aurora activity expected."
                made = self.tts.synthesize(tts_message, voice=voice_id, output_path=audio_path)
                if made:
                    audio_path = made  # the .m4a it became (compress_voice_note)
                    self.signal.send_message(self.owner_phone, "", attachments=[audio_path])
                    try:
                        os.remove(audio_path)
                    except:
                        pass

                # Clean up images
                for path in attachments:
                    try:
                        os.remove(path)
                    except:
                        pass
            else:
                logger.warning("No aurora images downloaded")

        except Exception as e:
            logger.error(f"Aurora check failed: {e}")

    # =========================================================================
    # Custom Heartbeats
    # =========================================================================

    def _setup_custom_heartbeats(self):
        """Set up custom heartbeat tasks from bridge config.
        Staggers start times by 30s per task to prevent checkpoint race conditions
        when multiple heartbeats fire simultaneously and try to generate images."""
        custom_tasks = get_custom_heartbeats()
        setup_count = 0

        for idx, task in enumerate(custom_tasks):
            if not task.get("enabled", False):
                continue

            task_id = task.get("id", "")
            choom_name = task.get("choom_name", "")
            interval = max(5, task.get("interval_minutes", 60))
            prompt = task.get("prompt", "")
            respect_quiet = task.get("respect_quiet", True)

            if not task_id or not choom_name or not prompt:
                continue

            def run_custom_heartbeat(
                tid=task_id, cn=choom_name, p=prompt, rq=respect_quiet
            ):
                self._execute_custom_heartbeat(tid, cn, p, rq)

            # Stagger start times: each heartbeat starts 30s after the previous one
            stagger_seconds = setup_count * 30
            start_time = datetime.now() + timedelta(minutes=interval, seconds=stagger_seconds)
            self.scheduler.add_job(
                run_custom_heartbeat,
                IntervalTrigger(minutes=interval, start_date=start_time),
                id=task_id,
                replace_existing=True
            )
            setup_count += 1
            logger.info(f"Custom heartbeat: {task_id} -> {choom_name} every {interval}min (stagger +{stagger_seconds}s)")

        if setup_count:
            logger.info(f"Set up {setup_count} custom heartbeats (staggered by 30s each)")

    def _reload_custom_heartbeats(self):
        """Check for config changes and update custom heartbeat schedules"""
        custom_tasks = get_custom_heartbeats()
        current_ids = set()

        for task in custom_tasks:
            task_id = task.get("id", "")
            if not task_id:
                continue
            current_ids.add(task_id)

            if not task.get("enabled", False):
                # Remove only if it's actually scheduled — get_job returns None
                # (does not raise) when missing, so we have to check explicitly.
                # Without this guard the reload loop spammed a WARNING +
                # INFO every minute for every disabled heartbeat.
                if self.scheduler.get_job(task_id) is not None:
                    self.remove_task(task_id)
                    logger.info(f"Disabled custom heartbeat: {task_id}")
                continue

            choom_name = task.get("choom_name", "")
            interval = max(5, task.get("interval_minutes", 60))
            prompt = task.get("prompt", "")
            respect_quiet = task.get("respect_quiet", True)

            if not choom_name or not prompt:
                continue

            # Check if job already exists with same interval
            try:
                existing = self.scheduler.get_job(task_id)
                if existing:
                    # Job exists — only reschedule if interval changed
                    continue
            except Exception:
                pass

            # New or needs scheduling
            def run_custom_heartbeat(
                tid=task_id, cn=choom_name, p=prompt, rq=respect_quiet
            ):
                self._execute_custom_heartbeat(tid, cn, p, rq)

            self.add_interval_task(task_id, run_custom_heartbeat, minutes=interval)
            logger.info(f"Scheduled custom heartbeat: {task_id}")

        # Remove stale jobs that are no longer in config
        for job in self.scheduler.get_jobs():
            if job.id.startswith("custom_hb_") and job.id not in current_ids:
                self.remove_task(job.id)
                logger.info(f"Removed stale custom heartbeat: {job.id}")

    def _reload_cron_tasks(self):
        """Reload cron task schedules from bridge-config.json (picks up UI changes)"""
        try:
            task_config = load_task_config()
            tasks = task_config.get("tasks", {})

            # Map of cron task IDs to their config keys and handler functions
            cron_defs = {
                "morning_briefing": {
                    "cfg": tasks.get("morning_briefing", {}),
                    "default_enabled": True,
                    "default_time": "07:00",
                    "func": self._morning_briefing,
                },
                "db_backup": {
                    "cfg": tasks.get("db_backup", {}),
                    "default_enabled": True,
                    "default_time": "03:00",
                    "func": self._backup_databases,
                },
                "goal_review": {
                    "cfg": tasks.get("goal_review", {}),
                    "default_enabled": False,
                    "default_time": "09:00",
                    "func": self._goal_review,
                },
                "yt_download": {
                    "cfg": tasks.get("yt_download", {}),
                    "default_enabled": False,
                    "default_time": "04:00",
                    "func": self._yt_download,
                },
                "selfie_backup": {
                    "cfg": tasks.get("selfie_backup", {}),
                    "default_enabled": False,
                    "default_time": "04:00",
                    "func": self._backup_selfies,
                    "extra_cron": {"day_of_week": "sun"},
                },
            }

            for task_id, defn in cron_defs.items():
                cfg = defn["cfg"]
                enabled = cfg.get("enabled", defn["default_enabled"])
                time_str = cfg.get("time", defn["default_time"])
                hour, minute = map(int, time_str.split(':'))

                existing = self.scheduler.get_job(task_id)
                if not enabled:
                    if existing:
                        self.remove_task(task_id)
                        logger.info(f"Cron task disabled: {task_id}")
                    continue

                # Check if schedule changed
                if existing and hasattr(existing.trigger, 'fields'):
                    fields = {f.name: f for f in existing.trigger.fields}
                    cur_hour = int(str(fields.get('hour', '')))
                    cur_minute = int(str(fields.get('minute', '')))
                    if cur_hour == hour and cur_minute == minute:
                        continue  # No change

                # Add or reschedule
                extra = defn.get("extra_cron", {})
                self.add_cron_task(task_id, defn["func"], hour=hour, minute=minute, **extra)
                logger.info(f"Cron task rescheduled: {task_id} → {time_str}")

        except Exception as e:
            logger.error(f"Failed to reload cron tasks: {e}")

    def _check_triggers(self):
        """Queue manual triggers without blocking the ten-second poller."""
        try:
            config = load_task_config()
            triggers = config.get("pending_triggers", [])
            if not triggers:
                return

            to_queue = []
            with self._manual_trigger_lock:
                for trigger in triggers:
                    trigger_key = json.dumps(
                        trigger, sort_keys=True, separators=(",", ":")
                    )
                    if trigger_key in self._active_manual_trigger_keys:
                        continue
                    self._active_manual_trigger_keys.add(trigger_key)
                    to_queue.append((trigger_key, trigger))

            if not to_queue:
                return

            try:
                self.scheduler.add_job(
                    self._process_manual_trigger_batch,
                    "date",
                    run_date=datetime.now(timezone.utc),
                    args=[to_queue],
                    id=f"manual_trigger_{uuid.uuid4().hex}",
                    replace_existing=False,
                    misfire_grace_time=300,
                )
            except Exception:
                with self._manual_trigger_lock:
                    for trigger_key, _ in to_queue:
                        self._active_manual_trigger_keys.discard(trigger_key)
                logger.exception(
                    "Failed to queue %d manual trigger(s)", len(to_queue)
                )
                return

            logger.info(
                "Queued %d manual trigger(s) for background execution",
                len(to_queue),
            )

        except Exception as e:
            logger.error(f"Trigger check failed: {e}")

    def _process_manual_trigger_batch(self, queued_triggers):
        """Run one claimed trigger batch sequentially off the polling job."""
        for trigger_key, trigger in queued_triggers:
            self._process_manual_trigger(trigger, trigger_key)

    def _process_manual_trigger(self, trigger: Dict[str, Any], trigger_key: str):
        """Execute a claimed manual trigger and remove it when finished."""
        try:
            if not isinstance(trigger, dict):
                logger.warning("Ignoring malformed manual trigger: expected an object")
                return

            task_id = trigger.get("taskId", "")
            task_type = trigger.get("taskType", "")
            logger.info(f"Processing manual trigger: {task_id} (type={task_type})")

            try:
                if task_type == "cron":
                    self._run_cron_task(task_id)
                elif task_type == "heartbeat":
                    self._run_heartbeat_task(task_id)
                elif task_type == "automation":
                    self._run_automation_task(task_id)
                else:
                    logger.warning(f"Unknown trigger type: {task_type}")
            except Exception as e:
                logger.error(f"Trigger execution failed for {task_id}: {e}")
        finally:
            with self._manual_trigger_lock:
                self._active_manual_trigger_keys.discard(trigger_key)

                try:
                    config = load_task_config()
                    pending = config.get("pending_triggers", [])
                    remaining = [
                        pending_trigger
                        for pending_trigger in pending
                        if json.dumps(
                            pending_trigger, sort_keys=True, separators=(",", ":")
                        ) != trigger_key
                    ]
                    if len(remaining) != len(pending):
                        config["pending_triggers"] = remaining
                        if not save_task_config(config):
                            logger.error(
                                "Failed to persist completion of manual trigger: %s",
                                trigger_key,
                            )
                except Exception as e:
                    logger.error(f"Failed to remove completed manual trigger: {e}")


    def _run_cron_task(self, task_id: str):
        """Run a cron task on demand"""
        task_map = {
            "morning_briefing": self._morning_briefing,
            "goal_review": self._goal_review,
            "weather_check_07:00": self._weather_check,
            "weather_check_12:00": self._weather_check,
            "weather_check_18:00": self._weather_check,
            "aurora_check_12:00": self._aurora_check,
            "aurora_check_18:00": self._aurora_check,
            "system_health": self._system_health_check,
            "db_backup": self._backup_databases,
            "yt_download": self._yt_download,
            "selfie_backup": self._backup_selfies,
            "nightly_doctor": self._nightly_doctor,
        }
        func = task_map.get(task_id)
        if func:
            logger.info(f"Manual trigger: running cron task {task_id}")
            func()
        else:
            logger.warning(f"Unknown cron task: {task_id}")

    def _run_heartbeat_task(self, task_id: str):
        """Run a custom heartbeat on demand (bypasses quiet period)"""
        custom_tasks = get_custom_heartbeats()
        for task in custom_tasks:
            if task.get("id") == task_id:
                choom_name = task.get("choom_name", "")
                prompt = task.get("prompt", "")
                if choom_name and prompt:
                    logger.info(f"Manual trigger: running heartbeat {task_id} -> {choom_name}")
                    # Bypass quiet period for manual triggers
                    self._execute_custom_heartbeat(task_id, choom_name, prompt, respect_quiet=False)
                return
        logger.warning(f"Custom heartbeat not found: {task_id}")

    def _record_heartbeat_result(self, task_id: str, choom_name: str, response):
        """Record heartbeat result and write reflection log.
        Called after every custom heartbeat execution."""
        try:
            import json
            import re
            from presence_heartbeat import DATA_DIR

            # Check for pending action (written by presence_heartbeat.py)
            pending_file = os.path.join(DATA_DIR, f"{choom_name.lower()}_pending.json")
            if not os.path.exists(pending_file):
                return

            with open(pending_file, "r") as f:
                pending = json.load(f)

            action_id = pending.get("action_id", "ooda")

            # Extract summary
            summary = ""
            if response and response.content:
                for tc in (response.tool_calls or []):
                    if tc.get("name") == "heartbeat_complete":
                        args = tc.get("arguments") or {}
                        tc_summary = args.get("summary", "")
                        if isinstance(tc_summary, str) and tc_summary.strip():
                            summary = tc_summary.strip()
                            break
                if not summary:
                    match = re.search(
                        r'(?:\[HEARTBEAT_SUMMARY:\s*(.+?)\]|HB_SUMMARY\s*=\s*(.+?)(?:\n|$))',
                        response.content,
                    )
                    if match:
                        summary = (match.group(1) or match.group(2) or "").strip()
                if not summary:
                    summary = "ooda heartbeat"

            # Write reflection to JSONL (append-only log for anti-repetition + history)
            reflection = {
                "timestamp": datetime.now().isoformat(),
                "task_id": task_id,
                "choom_name": choom_name,
                "action_id": action_id,
                "summary": summary,
                "response_length": len(response.content) if response and response.content else 0,
                "tool_calls": len(response.tool_calls) if response and response.tool_calls else 0,
                "had_images": bool(response and response.images),
            }
            reflections_file = os.path.join(DATA_DIR, f"{choom_name.lower()}_reflections.jsonl")
            with open(reflections_file, "a") as f:
                f.write(json.dumps(reflection) + "\n")

            # Store last heartbeat info for deferred reward (user response detection)
            if not hasattr(self, "_last_heartbeat"):
                self._last_heartbeat = {}
            import time as time_mod
            self._last_heartbeat[choom_name.lower()] = {
                "timestamp": time_mod.time(),
                "action_id": action_id,
            }

            # Update internal continuity state from heartbeat content
            try:
                from presence_heartbeat import update_self_state_from_heartbeat
                response_text = response.content if response and response.content else ""
                update_self_state_from_heartbeat(choom_name, summary, response_text)
            except Exception as e:
                logger.warning(f"Failed to update self state for {choom_name}: {e}")

            # Clean up pending file
            os.remove(pending_file)

            logger.info(
                f"Heartbeat recorded: {choom_name} -> summary='{summary[:60]}'"
            )

        except Exception as e:
            logger.warning(f"Failed to record heartbeat result: {e}")

    def _resolve_heartbeat_prompt(self, task: dict, fallback_prompt: str) -> str:
        """Resolve the prompt for a heartbeat task.
        If the task has a prompt_script field pointing to a Python file with a
        generate_prompt() function, call it to get a dynamic prompt.
        Otherwise fall back to the static prompt string."""
        script_path = task.get("prompt_script", "")
        if not script_path:
            return fallback_prompt

        try:
            import importlib.util
            from paths import WORKSPACE_ROOT

            # Resolve path relative to WORKSPACE_ROOT, fallback to signal-bridge dir
            full_path = os.path.join(WORKSPACE_ROOT, script_path)
            if not os.path.isfile(full_path):
                # Also check relative to signal-bridge directory (for built-in scripts)
                alt_path = os.path.join(os.path.dirname(__file__), script_path)
                if os.path.isfile(alt_path):
                    full_path = alt_path
                else:
                    logger.warning(f"Heartbeat prompt_script not found: {full_path}")
                    return fallback_prompt

            # Import the module dynamically
            spec = importlib.util.spec_from_file_location("heartbeat_prompt_script", full_path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)

            if not hasattr(mod, "generate_prompt"):
                logger.warning(f"prompt_script {script_path} has no generate_prompt() function")
                return fallback_prompt

            # Pass choom_name if the script accepts it (backward compatible)
            import inspect
            sig = inspect.signature(mod.generate_prompt)
            if 'choom_name' in sig.parameters:
                dynamic_prompt = mod.generate_prompt(choom_name=task.get("choom_name", ""))
            else:
                dynamic_prompt = mod.generate_prompt()
            if not dynamic_prompt or not isinstance(dynamic_prompt, str):
                logger.warning(f"prompt_script {script_path} returned invalid prompt: {type(dynamic_prompt)}")
                return fallback_prompt

            logger.info(f"Dynamic prompt generated from {script_path} ({len(dynamic_prompt)} chars)")
            return dynamic_prompt

        except Exception as e:
            logger.error(f"Failed to run prompt_script {script_path}: {e}")
            return fallback_prompt

    def _execute_custom_heartbeat(self, task_id: str, choom_name: str, prompt: str, respect_quiet: bool) -> bool:
        """Run one heartbeat / self follow-up. Returns False only when the run
        itself failed (exception); deferrals (quiet hours, owner active) return
        True because nothing went wrong. On failure the owner gets ONE short
        Signal line — before 2026-09-12 the error was only logged, the follow-up
        was marked "fired", and a wake-up that died looked like she chose to
        stop."""
        """Execute a single custom heartbeat"""
        if respect_quiet and is_quiet_period():
            logger.warning(f"Custom heartbeat {task_id} suppressed (quiet period)")
            return True

        # Re-read config to get the latest prompt and choom_name
        # (closure values from setup time may be stale after settings edits)
        custom_tasks = get_custom_heartbeats()
        task_config = None
        for task in custom_tasks:
            if task.get("id") == task_id:
                choom_name = task.get("choom_name", choom_name)
                prompt = task.get("prompt", prompt)
                task_config = task
                break

        # If the task has a prompt_script, use it to generate a dynamic prompt
        if task_config:
            prompt = self._resolve_heartbeat_prompt(task_config, prompt)

        # Skip if user is actively chatting with this Choom (avoid concurrent responses)
        if self.choom.is_user_active(choom_name, window_seconds=120):
            logger.info(f"Custom heartbeat {task_id} deferred: user active with {choom_name}")
            return True

        # Per-task model override: if the heartbeat has a model configured,
        # pass it through so route.ts applies it as Layer 4 (highest priority)
        task_model_override = None
        if task_config:
            task_model = task_config.get("model")
            if task_model:
                task_model_override = {
                    "model": task_model,
                    "provider_id": task_config.get("provider_id"),
                }
                logger.info(f"  Task model override: {task_model} (provider: {task_config.get('provider_id', 'local')})")

        logger.info(f"Running custom heartbeat: {task_id} -> {choom_name}")
        try:
            # Fresh chat per heartbeat: prior heartbeats in the persistent chat
            # contained legacy "HB_SUMMARY = ..." text; weak local models mimic
            # their own prior outputs regardless of what the current prompt says.
            # Anti-repetition context is already injected via the prompt's
            # `anti_rep` block — we don't need chat history for continuity.
            response = self.choom.send_message(
                choom_name, prompt,
                is_heartbeat=True,
                fresh_chat=True,
                task_model_override=task_model_override,
            )

            if response.content:
                # Clean LLM output before Signal delivery
                import re
                display_content = response.content

                # 1. Strip machine-readable summary tags — broad coverage:
                #    - [HEARTBEAT_SUMMARY: ...] / [HEARTBEAT SUMMARY: ...] / HEARTBEAT_SUMMARY = ...
                #    - HB_SUMMARY = ... / HB SUMMARY: ... / **HB_SUMMARY**: ...
                #    Handles = or :, underscore or space, optional markdown bold/brackets.
                display_content = re.sub(
                    r'\n?\*{0,2}\[?HEARTBEAT[_ ]SUMMARY\]?\*{0,2}\s*[:=]\s*[^\n\]]*\]?',
                    '', display_content
                )
                display_content = re.sub(
                    r'\n?\*{0,2}HB[_ ]SUMMARY\*{0,2}\s*[:=]\s*[^\n]*',
                    '', display_content
                )

                # 2. Strip trailing self-referential confirmations (LLM describing what it just did)
                trailing_patterns = [
                    r'\n+(?:Done|All done|All set)[\s\S]{0,300}$',
                    r'\n+(?:The )?[Nn]otification (?:has been |was )?sent[\s\S]{0,200}$',
                    r'\n+I(?:\'ve| have)? (?:just )?sent you [\s\S]{0,200}$',
                    r'\n+(?:Message|Heartbeat) (?:has been |was )?(?:delivered|sent)[\s\S]{0,200}$',
                    # "Check-in sent, and I refreshed my memory notes — house is
                    # steady … while Donny recovers" (a third-person housekeeping
                    # paragraph after the real message, 2026-09-14).
                    r'\n+(?:Check-in|Note|Update|Reply|Text|Goodnight|Greeting) (?:has been |was |is )?(?:sent|delivered|queued)\b[\s\S]{0,400}$',
                ]
                for pat in trailing_patterns:
                    display_content = re.sub(pat, '', display_content, flags=re.IGNORECASE)

                # 3. Repetition-loop detection — truncate at first run of an 15+ char substring repeating 5+ times
                rep_match = re.search(r'(.{15,}?)(?:\1){4,}', display_content)
                if rep_match:
                    cutoff = rep_match.start()
                    logger.warning(
                        f"Heartbeat [{choom_name}] repetition loop detected at char {cutoff}, truncating"
                    )
                    display_content = display_content[:cutoff].rstrip()

                display_content = display_content.strip()

                # If scrubbing emptied the content entirely, skip delivery rather
                # than falling back to raw (which would leak HB_SUMMARY tags to
                # Signal and TTS). This happens when the model emits ONLY the tag.
                if not display_content:
                    logger.warning(
                        f"Heartbeat [{choom_name}] produced only scrubbed content — "
                        f"skipping Signal delivery (raw len={len(response.content)})"
                    )
                    # Still run UCB1 scoring below so the bad attempt is logged.
                    self._record_heartbeat_result(task_id, choom_name, response)
                    return

                self.send_message_to_owner(
                    display_content,
                    include_audio=True,
                    choom_name=choom_name
                )

                # Also deliver any images
                for img in response.images:
                    img_url = img.get("url", "")
                    if img_url:
                        try:
                            import base64
                            import tempfile
                            # Decode base64 image and send as attachment
                            if img_url.startswith("data:"):
                                img_data = base64.b64decode(img_url.split(",")[1])
                            else:
                                img_data = base64.b64decode(img_url)
                            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
                                f.write(img_data)
                                img_path = f.name
                            self.signal.send_message(
                                self.owner_phone,
                                f"[{choom_name}]",
                                attachments=[img_path]
                            )
                            import os
                            os.remove(img_path)
                        except Exception as img_err:
                            logger.warning(f"Failed to send heartbeat image: {img_err}")

                logger.info(f"Custom heartbeat {task_id} delivered")

            # --- Presence Engine: record heartbeat result for UCB1 learning ---
            self._record_heartbeat_result(task_id, choom_name, response)
            return True

        except Exception as e:
            logger.error(f"Custom heartbeat {task_id} failed: {e}")
            try:
                self.send_message_to_owner(
                    f"({choom_name}) My scheduled wake-up hit an error and didn't finish: {str(e)[:200]}",
                    include_audio=False,
                    choom_name=choom_name,
                )
            except Exception as notify_err:
                logger.warning(f"Could not notify owner about heartbeat failure: {notify_err}")
            return False

    # =========================================================================
    # Self-Followups (Choom-scheduled one-shot heartbeats)
    # =========================================================================

    # Layout: data/self_followups/{choomIdSafe}/{pending|fired|cancelled|error}/sf_xxx.json
    # State transitions are atomic POSIX renames between bucket dirs — no shared file,
    # no read-modify-write race with the Node side that writes new pending entries.
    _SF_QUEUE_ROOT = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "data", "self_followups")
    )
    _SF_CLEANUP_TTL_DAYS = 30

    # ── Routines (2026-09-12) ─────────────────────────────────────────────
    # Mirror of nextjs-app/lib/self-followup-recurrence.ts. A pending entry with
    # a `repeat` rule is re-queued as a NEW pending file for its next occurrence
    # the moment it is claimed, so a routine lives on as exactly one pending
    # entry. Cancelling that entry (Node side) ends the series.
    _SF_WEEKDAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]

    @staticmethod
    def _sf_next_occurrence(repeat: dict, after: datetime) -> Optional[datetime]:
        import calendar as _cal
        try:
            rule = str(repeat.get("rule") or "").lower()
            hh, mm = [int(x) for x in str(repeat.get("time") or "").split(":")[:2]]
            tz = ZoneInfo(str(repeat.get("tz") or "America/Denver"))
        except Exception:
            return None
        if rule not in ("daily", "weekdays", "weekly", "monthly"):
            return None
        local_after = after.astimezone(tz)

        def at(y: int, m: int, d: int) -> datetime:
            return datetime(y, m, d, hh, mm, tzinfo=tz)

        if rule == "monthly":
            dom = max(1, min(28, int(repeat.get("day_of_month") or local_after.day)))
            y, m = local_after.year, local_after.month
            for _ in range(14):
                c = at(y, m, dom)
                if c > after:
                    return c
                m += 1
                if m > 12:
                    m, y = 1, y + 1
            return at(y, m, dom)

        want_day = str(repeat.get("day") or "").lower()[:3]
        if rule == "weekly" and want_day not in ScheduledTaskManager._SF_WEEKDAYS:
            want_day = ScheduledTaskManager._SF_WEEKDAYS[(local_after.weekday() + 1) % 7]
        day = local_after.date()
        for _ in range(16):
            c = at(day.year, day.month, day.day)
            wd = ScheduledTaskManager._SF_WEEKDAYS[(c.weekday() + 1) % 7]  # python: mon=0 → our sun=0 index
            ok = (rule == "daily") or (rule == "weekdays" and wd not in ("sat", "sun")) or (rule == "weekly" and wd == want_day)
            if ok and c > after:
                return c
            day = day + timedelta(days=1)
        return at(day.year, day.month, day.day)

    def _sf_requeue_routine(self, choom_root: str, entry: dict, now: datetime) -> Optional[str]:
        """Write the next occurrence of a routine as a fresh pending file.
        Returns the new id, or None (not a routine / could not compute)."""
        import json
        import uuid
        repeat = entry.get("repeat")
        if not isinstance(repeat, dict):
            return None
        # "after" is the later of now and the fired trigger, so a routine that
        # fired late (bridge down) still lands on the next real occurrence.
        try:
            fired_trigger = datetime.fromisoformat(str(entry.get("trigger_at")).replace("Z", "+00:00"))
            if fired_trigger.tzinfo is None:
                fired_trigger = fired_trigger.replace(tzinfo=timezone.utc)
        except Exception:
            fired_trigger = now
        nxt = self._sf_next_occurrence(repeat, max(now, fired_trigger))
        if nxt is None:
            logger.error(f"self_followup routine {entry.get('id')}: bad repeat rule {repeat!r} — series ends")
            return None
        new_id = f"sf_{uuid.uuid4().hex[:8]}"
        new_entry = {
            "id": new_id,
            "choom_id": entry.get("choom_id"),
            "choom_name": entry.get("choom_name"),
            "prompt": entry.get("prompt"),
            "reason": entry.get("reason", ""),
            "trigger_at": nxt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "created_at": now.isoformat().replace("+00:00", "Z"),
            # When she wrote the words: the copy is new, the note isn't. Stamped at each re-queue, her
            # Oct 19 watch for Donny's trip told Genesis on Oct 26 she had written it "24 hours ago".
            "written_at": entry.get("written_at") or entry.get("created_at"),
            "consumed": False,
            "status": "pending",
            "repeat": repeat,
            "series_id": entry.get("series_id") or f"series_{uuid.uuid4().hex[:8]}",
            "requeued_from": entry.get("id"),
        }
        if entry.get("target") == "room":
            new_entry["target"] = "room"
            new_entry["room_id"] = entry.get("room_id")
        pending_dir = os.path.join(choom_root, "pending")
        os.makedirs(pending_dir, exist_ok=True)
        self._sf_atomic_write_json(os.path.join(pending_dir, f"{new_id}.json"), new_entry)
        logger.info(f"self_followup routine {entry.get('id')} → re-queued as {new_id} for {new_entry['trigger_at']} ({repeat.get('rule')} {repeat.get('time')} {repeat.get('day') or repeat.get('day_of_month') or ''})")
        return new_id

    def _sf_atomic_write_json(self, target: str, obj: dict) -> None:
        import json
        os.makedirs(os.path.dirname(target), exist_ok=True)
        tmp = f"{target}.tmp.{os.getpid()}.{int(datetime.now().timestamp() * 1000)}"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=2)
        os.replace(tmp, target)

    def _sf_migrate_legacy_jsonl(self) -> None:
        """One-shot migration: split any legacy {choom}.jsonl into per-entry files.
        Idempotent — if a target file already exists, it is left alone, and the
        legacy file is renamed away so we don't migrate twice. Safe to race with
        the Node-side migrator (the rename loser just no-ops)."""
        import json
        if not os.path.isdir(self._SF_QUEUE_ROOT):
            return
        for fname in os.listdir(self._SF_QUEUE_ROOT):
            if not fname.endswith(".jsonl"):
                continue
            fpath = os.path.join(self._SF_QUEUE_ROOT, fname)
            if not os.path.isfile(fpath):
                continue
            safe = fname[:-len(".jsonl")]
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    lines = [ln for ln in f.read().splitlines() if ln.strip()]
            except Exception:
                continue
            migrated = 0
            for line in lines:
                try:
                    entry = json.loads(line)
                except Exception:
                    continue
                if not entry.get("id"):
                    continue
                if entry.get("status") == "fired" or entry.get("fired_at"):
                    bucket = "fired"
                elif entry.get("status") == "cancelled" or entry.get("cancelled_at"):
                    bucket = "cancelled"
                elif entry.get("status") == "error":
                    bucket = "error"
                elif entry.get("consumed"):
                    bucket = "cancelled"
                else:
                    bucket = "pending"
                target = os.path.join(self._SF_QUEUE_ROOT, safe, bucket, f"{entry['id']}.json")
                if os.path.exists(target):
                    continue
                try:
                    self._sf_atomic_write_json(target, entry)
                    migrated += 1
                except Exception as e:
                    logger.warning(f"self_followup migrate: {entry['id']} → {bucket} failed: {e}")
            try:
                os.rename(fpath, f"{fpath}.migrated-{int(datetime.now().timestamp())}")
                logger.info(f"self_followup: migrated {migrated} entries from {fname}")
            except FileNotFoundError:
                pass  # another process already renamed it

    def _check_self_followups(self):
        """Scan {choom}/pending/*.json. For each due entry, atomically rename it
        into fired/ to claim it (so the Node-side cancel can't double-process it),
        then deliver as a one-shot heartbeat and update the file in place.

        New pending entries land as their own file in {choom}/pending/ from the
        Node side via atomic rename — there is no shared file to overwrite.
        """
        import json

        self._sf_migrate_legacy_jsonl()
        if not os.path.isdir(self._SF_QUEUE_ROOT):
            return

        now = datetime.now(timezone.utc)

        for choom_safe in os.listdir(self._SF_QUEUE_ROOT):
            choom_root = os.path.join(self._SF_QUEUE_ROOT, choom_safe)
            if not os.path.isdir(choom_root):
                continue
            pending_dir = os.path.join(choom_root, "pending")
            if not os.path.isdir(pending_dir):
                continue

            for fname in os.listdir(pending_dir):
                if not fname.endswith(".json"):
                    continue
                pending_path = os.path.join(pending_dir, fname)
                try:
                    with open(pending_path, "r", encoding="utf-8") as f:
                        entry = json.load(f)
                except FileNotFoundError:
                    continue  # cancelled out from under us
                except Exception as e:
                    logger.warning(f"self_followup: could not parse {pending_path}: {e}")
                    err_path = os.path.join(choom_root, "error", fname)
                    try:
                        os.makedirs(os.path.dirname(err_path), exist_ok=True)
                        os.rename(pending_path, err_path)
                    except FileNotFoundError:
                        pass
                    continue

                try:
                    trigger_at = datetime.fromisoformat(entry["trigger_at"].replace("Z", "+00:00"))
                except Exception:
                    logger.warning(f"self_followup: bad trigger_at on {entry.get('id')}, moving to error/")
                    entry["consumed"] = True
                    entry["status"] = "error"
                    err_path = os.path.join(choom_root, "error", fname)
                    try:
                        os.makedirs(os.path.dirname(err_path), exist_ok=True)
                        os.rename(pending_path, err_path)
                        self._sf_atomic_write_json(err_path, entry)
                    except FileNotFoundError:
                        pass
                    continue

                if trigger_at.tzinfo is None:
                    trigger_at = trigger_at.replace(tzinfo=timezone.utc)
                if trigger_at > now:
                    continue

                # Room re-entries DEFER (stay pending, retry next poll) if the user is
                # actively chatting with this Choom — avoids two concurrent requests to
                # the local model colliding (the "stepping on each other" empties).
                # Signal (1:1) followups keep their existing fire-path behavior below.
                is_room = entry.get("target") == "room" and bool(entry.get("room_id"))
                if is_room and self.choom.is_user_active(entry.get("choom_name") or "", window_seconds=120):
                    logger.info(f"Room-followup {entry.get('id')} deferred: user active with {entry.get('choom_name')} — will retry next poll")
                    continue
                # A background job that ended (start_background_job) waits too. Her own wake-ups
                # are dropped while Donny is talking with her (_execute_custom_heartbeat: a 10:40
                # project check-in while he is telling her about the project is rightly skipped),
                # but a job's end is news she would never hear again (2026-11-29).
                from_job = entry.get("from") == "background_job"
                from_house = entry.get("from") == "ha_note"  # a Home Assistant note: news too (2026-12-17)
                if (from_job or from_house) and self.choom.is_user_active(entry.get("choom_name") or "", window_seconds=120):
                    logger.info(f"Background-job wake-up {entry.get('id')} deferred: user active with {entry.get('choom_name')} — will retry next poll")
                    continue

                # Atomic claim — rename pending/X.json → fired/X.json before doing any work.
                # If Node cancelled it concurrently, the rename fails with ENOENT and we skip.
                fired_path = os.path.join(choom_root, "fired", fname)
                try:
                    os.makedirs(os.path.dirname(fired_path), exist_ok=True)
                    os.rename(pending_path, fired_path)
                except FileNotFoundError:
                    continue  # cancelled or already claimed

                # A routine re-queues its next occurrence right after the claim,
                # BEFORE firing: a crash or model failure mid-fire must not end
                # the series, and her own list_self_followups during the fired
                # turn already shows the next one (so she does not re-add it).
                requeued_as = None
                if isinstance(entry.get("repeat"), dict):
                    try:
                        requeued_as = self._sf_requeue_routine(choom_root, entry, now)
                    except Exception as rq_err:
                        logger.error(f"self_followup routine {entry.get('id')}: re-queue failed: {rq_err}")
                    if requeued_as:
                        entry["requeued_as"] = requeued_as

                choom_name = entry.get("choom_name") or "unknown"
                prompt = entry.get("prompt") or ""
                task_id = f"self_followup_{entry.get('id', 'unknown')}"

                logger.info(
                    f"Firing self-followup {entry.get('id')} → {choom_name} "
                    f"(scheduled {entry['trigger_at']}, reason: {entry.get('reason', '')})"
                )

                # Prepend situational awareness so the Choom has grounding
                # context when waking up (time, environment, sibling messages).
                # Pre-resolve what we can (presence, self-state) so the Choom
                # wakes up oriented rather than following a tool checklist.
                choom_lower = choom_name.lower().replace(" ", "_")
                local_now = now.astimezone(ZoneInfo("America/Denver"))
                now_str = local_now.strftime("%A, %B %d %Y at %I:%M %p")

                # Build grounding context from available state
                awareness_parts = [f"[You are waking up — it is {now_str}.]"]
                written = _note_written_line(entry.get("written_at") or entry.get("created_at"), now)
                from_studio = entry.get("from") == "glass_studio"  # Donny asked from Glass Studio (lib/glass-ideas.ts)
                if from_studio:
                    written = _from_studio_line(written)
                if from_job:
                    written = _FROM_JOB_LINE
                if from_house:
                    written = _FROM_HA_LINE
                if written:
                    awareness_parts.append(written)

                # Inject pre-resolved HA presence
                try:
                    from presence_heartbeat import _get_presence_context
                    presence = _get_presence_context()
                    if presence:
                        awareness_parts.append(presence)
                        awareness_parts.append(
                            '(Note: "Lazy Kay Ln, Animas" is Donny\'s home address.)'
                        )
                except Exception:
                    pass

                # Inject internal continuity state
                try:
                    from presence_heartbeat import _load_self_state, _format_self_state_block
                    self_state = _load_self_state(choom_name)
                    state_block = _format_self_state_block(self_state)
                    if state_block:
                        awareness_parts.append(state_block)
                except Exception:
                    pass

                # (A server-side pre-built grounding block was measured on
                # 2026-09-12 and lost every A/B pair; it stays opt-in in the app
                # — settings.llm.heartbeatGrounding — so the wording below has
                # to be right either way: if results are already attached, use
                # them.)
                #
                # The task is a note she wrote earlier, and it goes stale: the
                # canvas landed Sep 23 (all three stored it), yet 88 wake-ups
                # kept watching the driveway for it — 64 of them from notes
                # written AFTER it arrived, copying "canvas still due" forward
                # — and Genesis stored seven "still not arrived" memories. Her
                # one combined search ("recent conversations with Donny —
                # traverse, canvas delivery, huddle") ranked the arrival 163rd;
                # search_memories("canvas") had it in the top 3 at every one
                # of those wake-ups. So: one short search per assumption, at
                # the default 5 results (the recall benchmark: 3 results found
                # the truth 73% of the time on short lookups, 5 found 90%).
                # (Not for Glass Studio's request: it is Donny's, made just now, with nothing gone stale.)
                # (Nor for a job that just ended: the news below is minutes old, and the job's own
                # log and files are what she checks.)
                if not from_studio and not from_job and not from_house:
                    awareness_parts.append(
                        "Before your task, ground yourself in recent context — in ONE round if you can. "
                        "If your board is in this turn's context, start from it. "
                        "The task below is a note YOU wrote earlier: it says what was true THEN, and things "
                        "change (a package lands, a plan moves, Donny finishes what he owed). For EACH thing it "
                        "assumes that your board doesn't already settle — a delivery, an appointment, a plan, a "
                        "project step — call search_memories for that one thing on its own, e.g. "
                        "search_memories(\"canvas\"): one short search per thing, all in the same round. Newer "
                        "beats older: your board or your newest memory beats the note — if they disagree, the "
                        "note is out of date: act on the newer one, and never copy the note's old facts into new notes. "
                        "Alongside those, call whatever else the task needs: get_weather, get_calendar_events, "
                        "ha_get_home_status, check_inbox (what your sisters or Donny left for you), "
                        "workspace_list_files. If tool results already appear below this message, that IS your "
                        "grounding — use it, do not call those tools again."
                    )

                # Routines (2026-09-12): tell her what just happened to HER
                # schedule so she does not spend the wake re-planning it. A
                # routine that fired was already re-queued; a ladder of
                # one-shots that looks like a ritual can become one routine.
                try:
                    if requeued_as:
                        rep = entry.get("repeat") or {}
                        awareness_parts.append(
                            f"[This wake-up is one of your routines ({rep.get('rule')} at {rep.get('time')}"
                            f"{' on ' + str(rep.get('day')) if rep.get('day') else ''}). "
                            f"Its next occurrence is ALREADY queued as {requeued_as} — do not schedule it again "
                            "and do not cancel/re-add it. Just do the task.]"
                        )
                    else:
                        pend_dir = os.path.join(choom_root, "pending")
                        pend = [f for f in os.listdir(pend_dir) if f.endswith(".json")] if os.path.isdir(pend_dir) else []
                        if len(pend) >= 8:
                            has_routine = False
                            for pf in pend[:100]:
                                try:
                                    with open(os.path.join(pend_dir, pf), encoding="utf-8") as fh:
                                        if isinstance(json.load(fh).get("repeat"), dict):
                                            has_routine = True
                                            break
                                except Exception:
                                    continue
                            if not has_routine:
                                awareness_parts.append(
                                    f"[Scheduling note: you have {len(pend)} pending one-shot wake-ups. If some of them are "
                                    "the same ritual on repeat (morning presence, midday check-in, evening reflection…), "
                                    "schedule_self_followup now takes repeat=\"daily\"/\"weekdays\"/\"weekly\"/\"monthly\": ONE "
                                    "routine re-queues itself forever, so you can replace a ladder of copies with one entry "
                                    "and cancel the copies. Do this once, in one go, only if it is genuinely the same ritual — "
                                    "not as a task on every wake-up.]"
                                )
                except Exception:
                    pass
                # Her 9:08 PM delivery ended with a "*Self-Scheduling Update:*"
                # footer, read aloud on Signal (2026-09-12).
                awareness_parts.append(
                    "[Scheduling is housekeeping: whatever you queue or cancel this wake-up, do not report it "
                    "in your message to Donny — no 'self-scheduling update' footer. He hears every word.]"
                )

                awareness = "\n".join(awareness_parts) + "\n\n"
                prompt = awareness + prompt

                fire_status = "fired"
                fire_error: Optional[str] = None
                try:
                    if is_room:
                        # Re-enter the ROOM directly (NOT a heartbeat): the orchestrator
                        # gives the Choom the room transcript, persists her turn, lets the
                        # other sisters greet her, and pings the owner. Use the ORIGINAL
                        # prompt as her opening line — no heartbeat "waking up" framing
                        # (that framing is what left her confused/behind before).
                        self.choom.trigger_room_followup(
                            entry.get("room_id"),
                            entry.get("choom_id"),
                            entry.get("prompt") or "",
                        )
                    else:
                        # Private 1:1 followup — reuse the heartbeat delivery path.
                        # respect_quiet=False because the Choom scheduled this itself.
                        ok = self._execute_custom_heartbeat(
                            task_id=task_id,
                            choom_name=choom_name,
                            prompt=prompt,
                            respect_quiet=False,
                        )
                        if ok is False:
                            fire_status = "error"
                            fire_error = "heartbeat run failed (see signal-bridge.log)"
                except Exception as exec_err:
                    logger.error(f"self_followup fire failed for {entry.get('id')}: {exec_err}")
                    fire_status = "error"
                    fire_error = str(exec_err)

                entry["consumed"] = True
                entry["status"] = fire_status
                entry["fired_at"] = now.isoformat()
                if fire_error:
                    entry["error"] = fire_error

                final_path = fired_path if fire_status == "fired" else os.path.join(choom_root, "error", fname)
                if final_path != fired_path:
                    try:
                        os.makedirs(os.path.dirname(final_path), exist_ok=True)
                        os.rename(fired_path, final_path)
                    except FileNotFoundError:
                        pass
                try:
                    self._sf_atomic_write_json(final_path, entry)
                except Exception as write_err:
                    logger.error(f"self_followup: failed to update {final_path}: {write_err}")

        self._sf_cleanup_old_terminal()

    def _sf_cleanup_old_terminal(self) -> None:
        """Delete fired/ and cancelled/ entries older than _SF_CLEANUP_TTL_DAYS.
        Pending and error files are left alone (errors deserve manual review)."""
        if not os.path.isdir(self._SF_QUEUE_ROOT):
            return
        cutoff = datetime.now(timezone.utc).timestamp() - self._SF_CLEANUP_TTL_DAYS * 24 * 3600
        for choom_safe in os.listdir(self._SF_QUEUE_ROOT):
            choom_root = os.path.join(self._SF_QUEUE_ROOT, choom_safe)
            if not os.path.isdir(choom_root):
                continue
            for bucket in ("fired", "cancelled"):
                bdir = os.path.join(choom_root, bucket)
                if not os.path.isdir(bdir):
                    continue
                for fname in os.listdir(bdir):
                    if not fname.endswith(".json"):
                        continue
                    fpath = os.path.join(bdir, fname)
                    try:
                        if os.path.getmtime(fpath) < cutoff:
                            os.remove(fpath)
                    except FileNotFoundError:
                        pass
                    except Exception as e:
                        logger.warning(f"self_followup cleanup: could not remove {fpath}: {e}")

    # =========================================================================
    # Skill-Based Automations
    # =========================================================================

    def _setup_automations(self):
        """Set up skill-based automations from bridge config"""
        task_config = load_task_config()
        automations = task_config.get("automations", [])
        setup_count = 0

        for auto in automations:
            if not auto.get("enabled", False):
                continue

            auto_id = auto.get("id", "")
            schedule = auto.get("schedule", {})
            if not auto_id or not schedule:
                continue

            steps = auto.get("steps", [])
            if not steps:
                continue

            def run_automation(a=auto):
                self._execute_automation(a)

            sched_type = schedule.get("type", "cron")
            if sched_type == "interval":
                interval_mins = max(5, schedule.get("intervalMinutes", 60))
                self.add_interval_task(auto_id, run_automation, minutes=interval_mins)
            else:
                # Parse cron expression
                cron_str = schedule.get("cron", "")
                if cron_str:
                    try:
                        parts = cron_str.split()
                        if len(parts) >= 5:
                            trigger = CronTrigger(
                                minute=parts[0],
                                hour=parts[1],
                                day=parts[2],
                                month=parts[3],
                                day_of_week=parts[4]
                            )
                            self.scheduler.add_job(
                                run_automation,
                                trigger,
                                id=auto_id,
                                replace_existing=True
                            )
                        else:
                            logger.warning(f"Invalid cron expression for {auto_id}: {cron_str}")
                            continue
                    except Exception as e:
                        logger.warning(f"Failed to parse cron for {auto_id}: {e}")
                        continue
                else:
                    logger.warning(f"Automation {auto_id} has no cron expression")
                    continue

            setup_count += 1
            logger.info(f"Automation scheduled: {auto_id} ({auto.get('name', 'unnamed')})")

        if setup_count:
            logger.info(f"Set up {setup_count} automations")

    def _reload_automations(self):
        """Check for config changes and update automation schedules"""
        task_config = load_task_config()
        automations = task_config.get("automations", [])
        current_ids = set()

        for auto in automations:
            auto_id = auto.get("id", "")
            if not auto_id:
                continue
            current_ids.add(auto_id)

            if not auto.get("enabled", False):
                # Remove if disabled
                try:
                    self.scheduler.get_job(auto_id)
                    self.remove_task(auto_id)
                    logger.info(f"Disabled automation: {auto_id}")
                except Exception:
                    pass
                continue

            # Check if already scheduled
            try:
                existing = self.scheduler.get_job(auto_id)
                if existing:
                    continue
            except Exception:
                pass

            # New automation — schedule it
            steps = auto.get("steps", [])
            schedule = auto.get("schedule", {})
            if not steps or not schedule:
                continue

            def run_automation(a=auto):
                self._execute_automation(a)

            sched_type = schedule.get("type", "cron")
            if sched_type == "interval":
                interval_mins = max(5, schedule.get("intervalMinutes", 60))
                self.add_interval_task(auto_id, run_automation, minutes=interval_mins)
            else:
                cron_str = schedule.get("cron", "")
                if cron_str:
                    try:
                        parts = cron_str.split()
                        if len(parts) >= 5:
                            trigger = CronTrigger(
                                minute=parts[0],
                                hour=parts[1],
                                day=parts[2],
                                month=parts[3],
                                day_of_week=parts[4]
                            )
                            self.scheduler.add_job(
                                run_automation,
                                trigger,
                                id=auto_id,
                                replace_existing=True
                            )
                        else:
                            continue
                    except Exception:
                        continue
                else:
                    continue

            logger.info(f"Scheduled new automation: {auto_id}")

        # Remove stale automation jobs
        for job in self.scheduler.get_jobs():
            if job.id.startswith("auto_") and job.id not in current_ids:
                self.remove_task(job.id)
                logger.info(f"Removed stale automation: {job.id}")

    def _run_automation_task(self, auto_id: str):
        """Run an automation on demand (bypasses quiet period)"""
        task_config = load_task_config()
        automations = task_config.get("automations", [])
        for auto in automations:
            if auto.get("id") == auto_id:
                logger.info(f"Manual trigger: running automation {auto_id}")
                self._execute_automation(auto, respect_quiet=False)
                return
        logger.warning(f"Automation not found: {auto_id}")

    def _evaluate_conditions(self, automation: dict) -> bool:
        """Evaluate automation conditions. Returns True if conditions are met or no conditions set."""
        conditions = automation.get("conditions", [])
        if not conditions:
            return True  # No conditions = always run (preserves current behavior)

        logic = automation.get("conditionLogic", "all")  # "all" (AND) or "any" (OR)
        auto_id = automation.get("id", "unknown")

        # Check cooldown first
        cooldown = automation.get("cooldown", {})
        cooldown_minutes = cooldown.get("minutes", 0) if cooldown else 0
        if cooldown_minutes > 0:
            last_met = automation.get("lastConditionMet")
            if last_met:
                try:
                    last_dt = datetime.fromisoformat(last_met)
                    if datetime.now() - last_dt < timedelta(minutes=cooldown_minutes):
                        logger.debug(f"Automation {auto_id}: cooldown active (last fired {last_met})")
                        return False
                except (ValueError, TypeError):
                    pass

        results = []
        for condition in conditions:
            cond_type = condition.get("type", "no_condition")
            try:
                met = self._evaluate_single_condition(condition)
                results.append(met)
                logger.debug(f"Automation {auto_id}: condition {cond_type} = {met}")
            except Exception as e:
                logger.warning(f"Automation {auto_id}: condition {cond_type} eval failed: {e}")
                results.append(False)

        if logic == "any":
            passed = any(results)
        else:
            passed = all(results)

        if passed:
            # Update lastConditionMet timestamp
            try:
                cfg = load_task_config()
                for a in cfg.get("automations", []):
                    if a.get("id") == auto_id:
                        a["lastConditionMet"] = datetime.now().isoformat()
                        break
                save_task_config(cfg)
            except Exception as e:
                logger.warning(f"Failed to update lastConditionMet for {auto_id}: {e}")

        return passed

    def _evaluate_single_condition(self, condition: dict) -> bool:
        """Evaluate a single condition. Returns True if the condition is met."""
        cond_type = condition.get("type", "no_condition")

        if cond_type == "no_condition":
            return True

        if cond_type == "weather":
            return self._eval_weather_condition(condition)

        if cond_type == "time_range":
            return self._eval_time_range_condition(condition)

        if cond_type == "day_of_week":
            return self._eval_day_of_week_condition(condition)

        if cond_type == "calendar":
            return self._eval_calendar_condition(condition)

        if cond_type == "home_assistant":
            return self._eval_home_assistant_condition(condition)

        logger.warning(f"Unknown condition type: {cond_type}")
        return False

    def _eval_weather_condition(self, condition: dict) -> bool:
        """Evaluate weather condition: compare field with op and value"""
        field = condition.get("field", "temperature")  # temperature, windSpeed, humidity
        op = condition.get("op", "<")
        value = condition.get("value", 0)

        try:
            weather_data = self.choom.get_weather()
            current = weather_data.get("current", {})

            # Map field names to weather data keys
            field_map = {
                "temperature": "temperature",
                "windSpeed": "windSpeed",
                "humidity": "humidity",
                "temp": "temperature",
                "wind": "windSpeed",
            }
            actual_field = field_map.get(field, field)
            actual_value = current.get(actual_field)

            if actual_value is None:
                logger.warning(f"Weather field '{field}' not found in data")
                return False

            actual_value = float(actual_value)
            value = float(value)

            if op == "<": return actual_value < value
            if op == ">": return actual_value > value
            if op == "<=": return actual_value <= value
            if op == ">=": return actual_value >= value
            if op == "==": return actual_value == value
            return False
        except Exception as e:
            logger.warning(f"Weather condition eval failed: {e}")
            return False

    def _eval_time_range_condition(self, condition: dict) -> bool:
        """Evaluate time_range condition: current time between after and before"""
        after_str = condition.get("after", "00:00")
        before_str = condition.get("before", "23:59")

        try:
            now = datetime.now()
            after_parts = after_str.split(":")
            before_parts = before_str.split(":")
            after_time = now.replace(hour=int(after_parts[0]), minute=int(after_parts[1]), second=0)
            before_time = now.replace(hour=int(before_parts[0]), minute=int(before_parts[1]), second=59)

            if after_time <= before_time:
                return after_time <= now <= before_time
            else:
                # Overnight range (e.g., 22:00 - 06:00)
                return now >= after_time or now <= before_time
        except Exception as e:
            logger.warning(f"Time range condition eval failed: {e}")
            return False

    def _eval_day_of_week_condition(self, condition: dict) -> bool:
        """Evaluate day_of_week condition: check if today is in the allowed days"""
        days = condition.get("days", [])
        if not days:
            return True

        # Python weekday: Mon=0..Sun=6, but JS uses Sun=0..Sat=6
        # Convert: Python weekday() to JS day convention
        py_weekday = datetime.now().weekday()  # Mon=0
        # JS convention: Sun=0, Mon=1, ..., Sat=6
        js_day = (py_weekday + 1) % 7
        return js_day in days

    def _eval_calendar_condition(self, condition: dict) -> bool:
        """Evaluate calendar condition: check if there are events today"""
        has_events = condition.get("has_events")
        keyword = condition.get("keyword")

        try:
            google = get_google_client()
            events = google.get_todays_events()

            if keyword:
                # Check if any event matches the keyword
                keyword_lower = keyword.lower()
                matching = [e for e in events if keyword_lower in e.get('summary', '').lower()]
                return len(matching) > 0

            if has_events is not None:
                return (len(events) > 0) == has_events

            # Default: true if any events exist
            return len(events) > 0
        except Exception as e:
            logger.warning(f"Calendar condition eval failed: {e}")
            return False

    def _eval_home_assistant_condition(self, condition: dict) -> bool:
        """Evaluate home_assistant condition: compare entity state with op and value"""
        entity_id = condition.get("entity_id", "")
        op = condition.get("op", "==")
        target_value = condition.get("ha_value", "")

        if not entity_id:
            logger.warning("Home Assistant condition missing entity_id")
            return False

        try:
            # Read HA settings from bridge config
            bridge_config = load_task_config()
            ha_settings = bridge_config.get("homeAssistant", {})
            base_url = ha_settings.get("baseUrl", "")
            access_token = ha_settings.get("accessToken", "")

            if not base_url or not access_token:
                logger.warning("Home Assistant not configured in bridge config")
                return False

            # Fetch entity state
            import requests
            url = f"{base_url.rstrip('/')}/api/states/{entity_id}"
            resp = requests.get(url, headers={"Authorization": f"Bearer {access_token}"}, timeout=10)
            resp.raise_for_status()
            entity = resp.json()

            actual_state = entity.get("state", "")

            # Skip unavailable/unknown
            if actual_state in ("unavailable", "unknown"):
                logger.warning(f"HA entity {entity_id} is {actual_state}")
                return False

            # Try numeric comparison first
            try:
                actual_num = float(actual_state)
                target_num = float(target_value)
                if op == "<": return actual_num < target_num
                if op == ">": return actual_num > target_num
                if op == "<=": return actual_num <= target_num
                if op == ">=": return actual_num >= target_num
                if op == "==": return actual_num == target_num
                if op == "!=": return actual_num != target_num
            except (ValueError, TypeError):
                pass

            # Fall back to string comparison
            if op == "==": return actual_state == target_value
            if op == "!=": return actual_state != target_value
            logger.warning(f"HA condition: cannot compare '{actual_state}' {op} '{target_value}' as strings")
            return False

        except Exception as e:
            logger.warning(f"Home Assistant condition eval failed: {e}")
            return False

    def _execute_automation(self, automation: dict, respect_quiet: bool = None):
        """Execute an automation by sending a structured prompt to the target Choom"""
        auto_id = automation.get("id", "unknown")
        auto_name = automation.get("name", "Unnamed")
        choom_name = automation.get("choomName", self.default_choom)
        steps = automation.get("steps", [])

        if respect_quiet is None:
            respect_quiet = automation.get("respectQuiet", True)

        if respect_quiet and is_quiet_period():
            logger.debug(f"Automation {auto_id} suppressed (quiet period)")
            return

        # Skip if user is actively chatting with this Choom
        if self.choom.is_user_active(choom_name, window_seconds=120):
            logger.info(f"Automation {auto_id} deferred: user active with {choom_name}")
            return

        # Evaluate conditions before execution
        if not self._evaluate_conditions(automation):
            logger.info(f"Automation {auto_id}: conditions not met, skipping")
            return

        logger.info(f"Executing automation: {auto_name} ({auto_id}) -> {choom_name}")

        try:
            # Build a structured prompt describing the steps
            step_lines = []
            for i, step in enumerate(steps, 1):
                tool_name = step.get("toolName", "unknown_tool")
                args = step.get("arguments", {})
                args_str = ", ".join(f'{k}="{v}"' if isinstance(v, str) else f"{k}={v}"
                                     for k, v in args.items()) if args else "no arguments"
                step_lines.append(f"Step {i}: Use the `{tool_name}` tool with {args_str}")

            prompt = (
                f"Execute this automation: \"{auto_name}\"\n\n"
                + "\n".join(step_lines)
                + "\n\nExecute each step in order. If a step fails, note the error and continue with remaining steps. "
                + "After all steps, provide a brief summary of what was done."
            )

            response = self.choom.send_message(choom_name, prompt, fresh_chat=True)

            result = 'success'
            if response.content:
                # Check for error indicators in response
                error_indicators = ['failed', 'error', 'could not', 'unable to']
                if any(ind in response.content.lower() for ind in error_indicators):
                    result = 'partial'

                if automation.get("notifyOnComplete", True):
                    notification = f"Automation \"{auto_name}\" completed:\n\n{response.content}"
                    self.send_message_to_owner(
                        notification,
                        include_audio=False,
                        choom_name=choom_name
                    )

                # Also deliver any images
                for img in response.images:
                    img_url = img.get("url", "")
                    if img_url:
                        try:
                            import base64
                            import tempfile
                            if img_url.startswith("data:"):
                                img_data = base64.b64decode(img_url.split(",")[1])
                            else:
                                img_data = base64.b64decode(img_url)
                            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
                                f.write(img_data)
                                img_path = f.name
                            self.signal.send_message(
                                self.owner_phone,
                                f"[{choom_name}]",
                                attachments=[img_path]
                            )
                            import os
                            os.remove(img_path)
                        except Exception as img_err:
                            logger.warning(f"Failed to send automation image: {img_err}")
            else:
                result = 'failed'
                logger.warning(f"Automation {auto_id}: no response from {choom_name}")

            # Update lastRun and lastResult in bridge config
            try:
                cfg = load_task_config()
                automations_list = cfg.get("automations", [])
                for a in automations_list:
                    if a.get("id") == auto_id:
                        a["lastRun"] = datetime.now().isoformat()
                        a["lastResult"] = result
                        break
                cfg["automations"] = automations_list
                save_task_config(cfg)
            except Exception as e:
                logger.warning(f"Failed to update automation status: {e}")

            logger.info(f"Automation {auto_id} completed with result: {result}")

        except Exception as e:
            logger.error(f"Automation {auto_id} failed: {e}")

            # Update status to failed
            try:
                cfg = load_task_config()
                automations_list = cfg.get("automations", [])
                for a in automations_list:
                    if a.get("id") == auto_id:
                        a["lastRun"] = datetime.now().isoformat()
                        a["lastResult"] = 'failed'
                        break
                cfg["automations"] = automations_list
                save_task_config(cfg)
            except Exception:
                pass

    def _get_or_create_backup_folder(self, google, folder_name="Choom Backup", parent_id=None):
        """Find or create a Google Drive backup folder"""
        try:
            q = f"name='{folder_name}' and mimeType='application/vnd.google-apps.folder' and trashed=false"
            if parent_id:
                q += f" and '{parent_id}' in parents"
            results = google.drive_service.files().list(
                q=q, fields='files(id)', pageSize=1
            ).execute()
            files = results.get('files', [])
            if files:
                return files[0]['id']
        except Exception as e:
            logger.warning(f"Error searching for folder '{folder_name}': {e}")

        result = google.create_drive_folder(folder_name, parent_id)
        if result:
            logger.info(f"Created folder '{folder_name}': {result['id']}")
            return result['id']
        return None

    @staticmethod
    def _snapshot_sqlite_database(source: Path, destination: Path) -> None:
        """Atomically snapshot a SQLite database, including its WAL state."""
        if not source.is_file():
            raise FileNotFoundError(source)

        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=destination.parent,
            prefix=f".{destination.name}-",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)

        try:
            source_uri = f"{source.resolve().as_uri()}?mode=ro"
            with closing(sqlite3.connect(source_uri, uri=True, timeout=60)) as source_connection:
                with closing(sqlite3.connect(temporary_path, timeout=60)) as destination_connection:
                    source_connection.backup(destination_connection)
            temporary_path.replace(destination)
        finally:
            temporary_path.unlink(missing_ok=True)

    def _create_local_snapshot(self) -> Dict[str, Path]:
        """Create a local snapshot of config, state, and SQLite databases."""
        date_stamp = datetime.now().strftime('%Y-%m-%d')
        app_root = Path(APP_ROOT)
        snapshot_dir = app_root / "data" / "backups" / "daily" / date_stamp
        snapshot_dir.mkdir(parents=True, exist_ok=True)

        single_files = [
            (app_root / "services/signal-bridge/bridge-config.json", "bridge-config.json"),
            (app_root / ".env", "nextjs-app.env"),
            (app_root / "services/signal-bridge/.env", "signal-bridge.env"),
            (app_root / "services/signal-bridge/google_auth/credentials.json", "credentials.json"),
            (app_root / "services/signal-bridge/google_auth/token.json", "token.json"),
        ]
        for src, name in single_files:
            if src.exists():
                shutil.copy(str(src), str(snapshot_dir / name))

        # presence + sibling_journal were retired in the pnpm migration (heartbeat
        # rewrite); their dirs are stale, so they're no longer snapshotted.
        directories = [
            (app_root / "data/self_followups", "self_followups"),
            # Reference sheets and faces. Their rows are in dev.db, but the
            # files only exist here — lose the folder and every subject is an
            # empty shell that the UI can't rebuild.
            (app_root / "data/reference-images", "reference-images"),
        ]
        for src_dir, name in directories:
            if src_dir.is_dir():
                shutil.copytree(str(src_dir), str(snapshot_dir / name), dirs_exist_ok=True)

        # Resolved in paths.py so this agrees with the memory server on every
        # platform; the old inline ~/Documents default silently skipped
        # memories.db on macOS, where the store lives elsewhere.
        memory_data_dir = Path(MEMORY_DATA_DIR)
        database_files = [
            (app_root / "prisma/dev.db", "dev.db"),
            (memory_data_dir / "memory_db/memories.db", "memories.db"),
        ]
        database_snapshots: Dict[str, Path] = {}
        for source, name in database_files:
            if not source.is_file():
                logger.error("Local database snapshot skipped; source does not exist: %s", source)
                continue

            destination = snapshot_dir / name
            try:
                self._snapshot_sqlite_database(source, destination)
            except Exception as e:
                logger.error("Local database snapshot failed for %s: %s", source, e)
                continue

            database_snapshots[name] = destination
            logger.info("Local database snapshot created: %s", destination)

        # Rotate: keep 5 days (each snapshot carries the ~700 MB image database;
        # 14 of them were 4.7 GB, 2026-09-16)
        backups_root = app_root / "data" / "backups" / "daily"
        snapshots = sorted([d for d in backups_root.iterdir() if d.is_dir()], reverse=True)
        for old in snapshots[5:]:
            shutil.rmtree(str(old), ignore_errors=True)

        logger.info(f"Local snapshot created: {snapshot_dir}")
        return database_snapshots

    def _backup_databases(self):
        """Back up databases, configs, and state to Google Drive + local snapshot"""
        if not is_task_enabled("db_backup"):
            logger.debug("Database backup is disabled")
            return

        logger.info("Running daily full data backup")

        # Local snapshot first (fast, no network dependency). Google Drive receives
        # only these consistent SQLite snapshots, never a live database file.
        database_snapshots: Dict[str, Path] = {}
        try:
            database_snapshots = self._create_local_snapshot()
        except Exception as e:
            logger.error(f"Local snapshot failed: {e}")

        try:
            import tarfile
            google = get_google_client()

            # Force token refresh before upload to avoid expiry mid-transfer
            if google.creds and google.creds.expired and google.creds.refresh_token:
                from google.auth.transport.requests import Request
                google.creds.refresh(Request())
                logger.info("Refreshed Google credentials before backup upload")
            date_stamp = datetime.now().strftime('%Y-%m-%d')
            # Nothing goes to Google unencrypted (2026-12-10, backup_crypto.py): with no
            # age tool or no public key, nothing is uploaded and the owner hears why.
            why = backup_crypto.not_ready()
            if why:
                local = f" Today's local copy is in data/backups/daily/{date_stamp}." if database_snapshots else ""
                logger.error(f"Backup not sent to Google Drive: {why}")
                self.send_message_to_owner(
                    f"Backup not sent to Google Drive: {why}. Nothing was uploaded unencrypted.{local}",
                    include_audio=False, choom_name="System",
                )
                return

            folder_id = self._get_or_create_backup_folder(google)
            if not folder_id:
                raise RuntimeError("Failed to get/create 'Choom Backup' folder")

            uploaded = []
            failed: List[str] = []

            def upload(local_path: str, drive_name: str, label: str) -> None:
                # Each file on its own: a dropped dev.db upload used to end the
                # whole job, so the small files after it were never sent and
                # the message named only the error (2026-10-30).
                work = tempfile.mkdtemp(prefix="choom-backup-")
                try:
                    try:
                        sealed = self._encrypt_for_drive(local_path, work)
                    except Exception as e:
                        logger.error(f"Not backing up {label}: it could not be encrypted: {e}")
                        failed.append(f"{label} (not encrypted, so not sent: {e})")
                        return
                    send(str(sealed), drive_name + backup_crypto.SUFFIX, label)
                finally:
                    shutil.rmtree(work, ignore_errors=True)

            def send(local_path: str, drive_name: str, label: str) -> None:
                size = os.path.getsize(local_path)
                prefix = drive_name.split(date_stamp)[0]  # "dev-", "memories-", ...
                self._make_room_on_drive(google, folder_id, prefix, size)
                try:
                    result = google.upload_to_drive(local_path, folder_id, drive_name)
                except Exception as e:
                    logger.error(f"Failed to back up {label}: {e}")
                    failed.append(f"{label} ({e})")
                    return
                if result:
                    uploaded.append(drive_name)
                    logger.info(f"Backed up {label} as {drive_name}")
                else:
                    logger.error(f"Failed to back up {label}")
                    free = self._drive_free_bytes(google)
                    if free is not None and free < size:
                        failed.append(f"{label} (Google Drive is full: {free / 1e9:.1f} GB free, "
                                      f"it needs {size / 1e9:.1f} GB)")
                    else:
                        failed.append(label)

            # Upload transactionally consistent database snapshots.
            for base_name in ("dev.db", "memories.db"):
                file_path = database_snapshots.get(base_name)
                if file_path is None or not file_path.is_file():
                    logger.error(
                        "Skipping Google Drive backup for %s; local SQLite snapshot is unavailable",
                        base_name,
                    )
                    failed.append(f"{base_name} (no local snapshot)")
                    continue

                upload(str(file_path), f"{base_name.replace('.db', '')}-{date_stamp}.db", base_name)

            # Config bundle — all small config/state files in one tar.gz
            app_root = Path(APP_ROOT)
            bundle_files = [
                (app_root / "services/signal-bridge/bridge-config.json", "bridge-config.json"),
                (app_root / ".env", "nextjs-app.env"),
                (app_root / "services/signal-bridge/.env", "signal-bridge.env"),
                (app_root / "services/signal-bridge/google_auth/credentials.json", "google_auth/credentials.json"),
                (app_root / "services/signal-bridge/google_auth/token.json", "google_auth/token.json"),
            ]
            # presence + sibling_journal retired in the pnpm migration — only the
            # live self_followups state still needs off-site backup.
            bundle_dirs = [
                (app_root / "data/self_followups", "self_followups"),
            ]

            with tempfile.NamedTemporaryFile(suffix='.tar.gz', delete=False) as tmp:
                bundle_path = tmp.name

            try:
                with tarfile.open(bundle_path, 'w:gz') as tar:
                    for src, arcname in bundle_files:
                        if src.exists():
                            tar.add(str(src), arcname=arcname)
                    for src_dir, arcname in bundle_dirs:
                        if src_dir.is_dir():
                            tar.add(str(src_dir), arcname=arcname)

                upload(bundle_path, f"config-bundle-{date_stamp}.tar.gz", "config bundle")
            finally:
                os.unlink(bundle_path)

            # Reference images as their own archive: the library rows live in
            # dev.db, the pixels only live here. ~50MB, rotated like the DBs.
            ref_dir = app_root / "data/reference-images"
            if ref_dir.is_dir():
                with tempfile.NamedTemporaryFile(suffix='.tar.gz', delete=False) as tmp:
                    ref_path = tmp.name
                try:
                    with tarfile.open(ref_path, 'w:gz') as tar:
                        tar.add(str(ref_dir), arcname="reference-images")
                    upload(ref_path, f"reference-images-{date_stamp}.tar.gz", "reference images")
                finally:
                    os.unlink(ref_path)

            # The clips the Chooms' voices are cloned from (2026-12-10): they were only on
            # this Mac, apart from a one-off copy on Drive from Sep 7 that lacked the Drama 3
            # voices. ~130 MB, rotated like the rest.
            voices = [d for d in ("voices", "voices-prepared", "voices-drama3") if (Path(VOICES_ROOT) / d).is_dir()]
            if voices:
                with tempfile.NamedTemporaryFile(suffix='.tar.gz', delete=False) as tmp:
                    voices_path = tmp.name
                try:
                    with tarfile.open(voices_path, 'w:gz') as tar:
                        for d in voices:
                            tar.add(str(Path(VOICES_ROOT) / d), arcname=d)
                    upload(voices_path, f"voice-references-{date_stamp}.tar.gz", "voice references")
                finally:
                    os.unlink(voices_path)

            # The password vault (Vaultwarden, ~/opt/vaultwarden/README.md; 2026-12-10): a
            # consistent copy of its database with its keys and attachments. The items in it are
            # already encrypted with the owner's master password; this is the copy away from home.
            vault = Path(VAULT_DATA)
            if (vault / "db.sqlite3").is_file():
                stage = tempfile.mkdtemp(prefix="choom-vault-")
                try:
                    self._snapshot_sqlite_database(vault / "db.sqlite3", Path(stage) / "db.sqlite3")
                    vault_path = os.path.join(stage, "vaultwarden.tar.gz")
                    with tarfile.open(vault_path, 'w:gz') as tar:
                        tar.add(os.path.join(stage, "db.sqlite3"), arcname="vaultwarden/db.sqlite3")
                        for item in sorted(vault.iterdir()):
                            if not item.name.startswith("db.sqlite3") and item.name not in ("icon_cache", "tmp"):
                                tar.add(str(item), arcname=f"vaultwarden/{item.name}")
                    upload(vault_path, f"vaultwarden-{date_stamp}.tar.gz", "password vault")
                except Exception as e:
                    logger.error(f"Password vault backup failed: {e}")
                    failed.append(f"password vault ({e})")
                finally:
                    shutil.rmtree(stage, ignore_errors=True)

            if uploaded:
                logger.info(f"Full backup complete: {', '.join(uploaded)}")
                keep = self.DRIVE_BACKUPS_KEEP
                self._rotate_backups(google, folder_id, "dev-", keep)
                self._rotate_backups(google, folder_id, "memories-", keep)
                self._rotate_backups(google, folder_id, "reference-images-", keep)
                self._rotate_backups(google, folder_id, "config-bundle-", keep)
                self._rotate_backups(google, folder_id, "voice-references-", keep)
                self._rotate_backups(google, folder_id, "vaultwarden-", keep)
            else:
                logger.warning("Full backup: no files were uploaded")

            if failed:
                rest = " The rest uploaded." if uploaded else ""
                local = f" Today's local copy is in data/backups/daily/{date_stamp}." if database_snapshots else ""
                self.send_message_to_owner(
                    f"Backup incomplete: {', '.join(failed)} did not reach Google Drive.{rest}{local}",
                    include_audio=False, choom_name="System",
                )

        except Exception as e:
            logger.error(f"Full backup failed: {e}")
            try:
                self.send_message_to_owner(
                    f"Backup failed: {e}", include_audio=False, choom_name="System"
                )
            except Exception:
                pass

    def _backup_selfies(self):
        """Incremental backup of selfie images to Google Drive (weekly)"""
        if not is_task_enabled("selfie_backup"):
            logger.debug("Selfie backup is disabled")
            return

        logger.info("Running weekly selfie backup to Google Drive")

        try:
            import tarfile
            import tempfile
            from pathlib import Path

            selfies_root = Path(WORKSPACE_ROOT)
            marker_path = Path(APP_ROOT) / "data/backups/.selfie_last_backup"
            marker_path.parent.mkdir(parents=True, exist_ok=True)

            # Determine cutoff time for incremental backup
            cutoff = 0.0
            if marker_path.exists():
                cutoff = marker_path.stat().st_mtime

            google = get_google_client()
            root_folder_id = self._get_or_create_backup_folder(google)
            if not root_folder_id:
                raise RuntimeError("Failed to get/create 'Choom Backup' folder")

            selfies_folder_id = self._get_or_create_backup_folder(
                google, "Selfies", parent_id=root_folder_id
            )
            if not selfies_folder_id:
                raise RuntimeError("Failed to get/create 'Selfies' subfolder")

            date_stamp = datetime.now().strftime('%Y-%m-%d')
            uploaded = []

            for selfie_dir in sorted(selfies_root.glob("selfies_*")):
                if not selfie_dir.is_dir():
                    continue

                choom_slug = selfie_dir.name
                new_files = []

                camera_dir = selfie_dir / "camera"  # 72h security snapshots — not worth backing up
                for f in selfie_dir.rglob("*"):
                    if camera_dir in f.parents:
                        continue
                    if f.is_file() and f.stat().st_mtime > cutoff:
                        new_files.append(f)

                if not new_files:
                    logger.info(f"Selfie backup: no new files in {choom_slug}")
                    continue

                logger.info(f"Selfie backup: {len(new_files)} new files in {choom_slug}")

                with tempfile.NamedTemporaryFile(suffix='.tar.gz', delete=False) as tmp:
                    archive_path = tmp.name

                try:
                    with tarfile.open(archive_path, 'w:gz') as tar:
                        for f in new_files:
                            arcname = f"{choom_slug}/{f.relative_to(selfie_dir)}"
                            tar.add(str(f), arcname=arcname)

                    # Encrypted like the daily backup (backup_crypto.py); one that can't be
                    # encrypted isn't sent, and the job's failure message says why.
                    sealed = self._encrypt_for_drive(archive_path, os.path.dirname(archive_path))
                    drive_name = f"{choom_slug}-{date_stamp}.tar.gz{backup_crypto.SUFFIX}"
                    try:
                        result = google.upload_to_drive(str(sealed), selfies_folder_id, drive_name)
                    finally:
                        os.unlink(sealed)
                    if result:
                        uploaded.append(drive_name)
                        logger.info(f"Backed up {choom_slug} as {drive_name}")
                    else:
                        logger.error(f"Failed to upload {choom_slug}")
                finally:
                    os.unlink(archive_path)

                self._rotate_backups(google, selfies_folder_id, f"{choom_slug}-", 3)

            # Update marker on success
            if uploaded:
                marker_path.touch()
                logger.info(f"Selfie backup complete: {', '.join(uploaded)}")
            else:
                logger.info("Selfie backup: nothing new to upload")

        except Exception as e:
            logger.error(f"Selfie backup failed: {e}")
            try:
                self.send_message_to_owner(
                    f"Selfie backup failed: {e}", include_audio=False, choom_name="System"
                )
            except Exception:
                pass

    # Copies of each daily backup kept on Google Drive (Donny, 2026-12-03). The Drive
    # holds 18.25 GB and dev.db is ~2.7 GB: five copies (13.6 GB) left no room for the
    # next one, and the old ones are only deleted after a good upload.
    DRIVE_BACKUPS_KEEP = 3
    DRIVE_SPACE_MARGIN = 200 * 1024 * 1024

    def _encrypt_for_drive(self, local_path, folder) -> Path:
        """The encrypted copy of a backup file that goes to Google Drive (backup_crypto.py)."""
        return backup_crypto.encrypt(local_path, folder)

    def _drive_free_bytes(self, google) -> Optional[int]:
        """Free space on the Google account, or None when unknown or unlimited."""
        try:
            quota = google.drive_service.about().get(fields="storageQuota").execute()["storageQuota"]
            if not isinstance(quota, dict) or "limit" not in quota:
                return None
            return int(quota["limit"]) - int(quota.get("usage", 0))
        except Exception as e:
            logger.warning(f"Could not read Google Drive space: {e}")
            return None

    def _make_room_on_drive(self, google, folder_id: str, prefix: str, needed: int) -> None:
        """Delete this backup's oldest copies until `needed` bytes fit on Drive.

        Keeps at least DRIVE_BACKUPS_KEEP - 1 old copies (the new upload brings it back
        to DRIVE_BACKUPS_KEEP), so a failed upload never leaves fewer than that. Without
        this a full Drive refused the new copy every day, and the rotation that frees
        space only runs after a good upload (2026-12-03)."""
        free = self._drive_free_bytes(google)
        if free is None or free >= needed + self.DRIVE_SPACE_MARGIN:
            return
        try:
            files = google.drive_service.files().list(
                q=f"'{folder_id}' in parents and name contains '{prefix}' and trashed=false",
                fields='files(id, name, size, createdTime)',
                orderBy='createdTime',
                pageSize=100,
            ).execute().get('files', [])
        except Exception as e:
            logger.warning(f"Could not list {prefix}* backups to make room: {e}")
            return
        files = [f for f in files if f.get('name', '').startswith(prefix)]
        keep_at_least = max(self.DRIVE_BACKUPS_KEEP - 1, 1)
        while free < needed + self.DRIVE_SPACE_MARGIN and len(files) > keep_at_least:
            old = files.pop(0)
            try:
                google.drive_service.files().delete(fileId=old['id']).execute()
            except Exception as e:
                logger.warning(f"Could not delete {old['name']} to make room: {e}")
                return
            free += int(old.get('size') or 0)
            logger.info(f"Backup rotation: deleted {old['name']} early to make room on Google Drive")

    def _rotate_backups(self, google, folder_id: str, prefix: str, keep: int):
        """Delete old backups, keeping only the most recent N files matching prefix"""
        try:
            results = google.drive_service.files().list(
                q=f"'{folder_id}' in parents and name contains '{prefix}' and trashed=false",
                fields='files(id, name, createdTime)',
                orderBy='createdTime desc',
                pageSize=100
            ).execute()
            files = results.get('files', [])

            if len(files) > keep:
                for old_file in files[keep:]:
                    google.drive_service.files().delete(fileId=old_file['id']).execute()
                    logger.info(f"Backup rotation: deleted old backup {old_file['name']}")
        except Exception as e:
            logger.warning(f"Backup rotation failed for {prefix}*: {e}")

    def _yt_download(self):
        """Download new music from configured YouTube channels"""
        logger.info("Running YouTube music download")

        try:
            from yt_downloader import YouTubeDownloader

            task_config = load_task_config()
            yt_config = task_config.get("yt_downloader", {})
            channels = yt_config.get("channels", [])
            max_per = yt_config.get("max_videos_per_channel", 3)

            if not channels:
                logger.info("YouTube download: no channels configured")
                return

            enabled_channels = [c for c in channels if c.get("enabled", True)]
            if not enabled_channels:
                logger.info("YouTube download: no enabled channels")
                return

            dl = YouTubeDownloader()
            results = dl.run_all(enabled_channels, max_per_channel=max_per)
            summary = dl.format_summary(results)

            # Send notification if there were downloads or errors
            total_dl = sum(len(r["downloaded"]) for r in results)
            total_err = sum(len(r["errors"]) for r in results)

            # Persist the run report so it's viewable in the GUI Logs tab.
            try:
                import json as _json
                from datetime import datetime as _dt
                reports_dir = os.path.join(
                    os.path.dirname(__file__), "..", "..", "data", "yt_reports"
                )
                os.makedirs(reports_dir, exist_ok=True)
                ts = _dt.now()
                report_path = os.path.join(
                    reports_dir, f"yt-{ts.strftime('%Y-%m-%d_%H%M%S')}.json"
                )
                with open(report_path, "w") as fp:
                    _json.dump({
                        "generated_at": ts.isoformat(),
                        "total_downloaded": total_dl,
                        "total_errors": total_err,
                        "channels_run": len(enabled_channels),
                        "max_per_channel": max_per,
                        "results": results,
                        "formatted_text": summary,
                    }, fp, indent=2, default=str)
            except Exception as save_err:
                logger.warning(f"YouTube download: failed to save report — {save_err}")

            if total_dl > 0 or total_err > 0:
                self.send_message_to_owner(
                    summary,
                    include_audio=False,
                    choom_name="System"
                )

            logger.info(f"YouTube download complete: {total_dl} downloaded, {total_err} errors")

        except Exception as e:
            logger.error(f"YouTube download failed: {e}")

    def _signal_account_keepalive(self):
        """Refresh account with Signal servers to reset inactivity timer.
        Uses updateAccount (refreshes pre-keys + account attributes) instead of
        sendSyncRequest (which only syncs between devices and doesn't count as
        server-side activity).
        """
        try:
            if self.signal.connected:
                success = self.signal.refresh_account()
                if success:
                    logger.info("Signal account keepalive OK — inactivity timer reset")
                else:
                    logger.warning("Signal account keepalive FAILED — account may show inactivity warning")
            else:
                logger.warning("Signal account keepalive skipped — not connected to daemon")
        except Exception as e:
            logger.error(f"Signal account keepalive error: {e}")

    @staticmethod
    def _version_tuple(v):
        """Parse 'v0.14.5' / '0.14.5' into (0, 14, 5) for comparison."""
        try:
            return tuple(int(x) for x in str(v).lstrip("v").split(".") if x.isdigit())
        except Exception:
            return (0,)

    def _installed_signal_cli_version(self):
        """Read the installed signal-cli version from the daemon's service file
        (systemd on Linux, the launchd plist on macOS), then from SIGNAL_CLI_PATH,
        falling back to the highest version directory in /opt or ~/.local/opt.
        Before the plist and ~/.local/opt were read, the Mac always found None
        and skipped the check, so 0.14.8 and 0.14.9 came and went unannounced."""
        for svc in ("/etc/systemd/system/signal-cli-daemon.service",
                    os.path.expanduser("~/Library/LaunchAgents/com.choom.signal-cli-daemon.plist")):
            try:
                if os.path.exists(svc):
                    with open(svc) as f:
                        m = re.search(r"signal-cli-(\d+\.\d+\.\d+)", f.read())
                        if m:
                            return m.group(1)
            except Exception as e:
                logger.debug(f"Could not read {svc} for signal-cli version: {e}")

        m = re.search(r"signal-cli-(\d+\.\d+\.\d+)/", config.SIGNAL_CLI_PATH or "")
        if m:
            return m.group(1)

        versions = []
        for path in glob.glob("/opt/signal-cli-*") + glob.glob(os.path.expanduser("~/.local/opt/signal-cli-*")):
            m = re.search(r"signal-cli-(\d+\.\d+\.\d+)$", path)
            if m:
                versions.append(m.group(1))
        return max(versions, key=self._version_tuple) if versions else None

    def _latest_signal_cli_version(self):
        """Fetch the latest signal-cli release tag from GitHub. Returns None on error."""
        try:
            resp = requests.get(
                "https://api.github.com/repos/AsamK/signal-cli/releases/latest",
                headers={"Accept": "application/vnd.github+json",
                         "User-Agent": "choom-signal-bridge"},
                timeout=15,
            )
            resp.raise_for_status()
            tag = (resp.json().get("tag_name") or "").lstrip("v")
            return tag or None
        except Exception as e:
            logger.warning(f"Could not fetch latest signal-cli version: {e}")
            return None

    def _check_signal_cli_update(self):
        """Notify the owner when a newer signal-cli release exists.

        NOTIFY-ONLY by design: the owner wants to review release notes and the
        issues page before applying, so this never auto-upgrades. It points at
        upgrade-signal-cli.sh for the manual (and reversible) apply step, and
        notifies at most once per new version.
        """
        if not is_task_enabled("signal_cli_update_check"):
            logger.debug("signal-cli update check is disabled")
            return

        try:
            current = self._installed_signal_cli_version()
            latest = self._latest_signal_cli_version()
            if not current or not latest:
                logger.info(f"signal-cli update check skipped (current={current}, latest={latest})")
                return

            if self._version_tuple(latest) <= self._version_tuple(current):
                logger.info(f"signal-cli up to date (installed {current}, latest {latest})")
                return

            # Newer version available — notify once per version
            state_path = os.path.join(os.path.dirname(__file__), "signal_cli_update_state.json")
            last_notified = None
            try:
                with open(state_path) as f:
                    last_notified = json.load(f).get("last_notified")
            except Exception:
                pass

            if last_notified == latest:
                logger.info(f"signal-cli {latest} already notified; skipping")
                return

            script = os.path.join(os.path.dirname(__file__), "upgrade-signal-cli.sh")
            if config._IS_MACOS:
                # upgrade-signal-cli.sh is systemd-only
                apply = (
                    f"When ready, on the Mac follow \"Updating signal-cli\" in MAC-SETUP.md: "
                    f"unpack the JVM build into ~/.local/opt, point the daemon plist and "
                    f"SIGNAL_CLI_PATH at it, restart both services. The old version stays "
                    f"in ~/.local/opt for rollback."
                )
            else:
                apply = (
                    f"When ready, on the NUC run:\n"
                    f"  sudo {script} {latest}\n\n"
                    f"It backs up the current install and auto-rolls-back if the daemon "
                    f"fails to come up. The old version stays in /opt for instant rollback."
                )
            message = (
                f"signal-cli {latest} is available (you have {current}).\n\n"
                f"Not auto-applied — review first:\n"
                f"• Release notes: https://github.com/AsamK/signal-cli/releases/tag/v{latest}\n"
                f"• Issues: https://github.com/AsamK/signal-cli/issues\n\n"
                + apply
            )
            self.send_message_to_owner(message, include_audio=False, choom_name="System")

            try:
                with open(state_path, "w") as f:
                    json.dump({"last_notified": latest, "current_at_notify": current}, f)
            except Exception as e:
                logger.warning(f"Could not persist signal-cli update state: {e}")

            logger.info(f"Notified owner: signal-cli {latest} available (installed {current})")
        except Exception as e:
            logger.error(f"signal-cli update check failed: {e}")

    def _system_health_check(self):
        """Check system health and alert on issues (respects quiet period)"""
        if not is_task_enabled("system_health"):
            logger.debug("System health check is disabled")
            return

        logger.info("Running system health check")

        try:
            health = self.choom.check_health()

            if 'error' in health:
                if not is_quiet_period():
                    self.send_message_to_owner(
                        f"System Alert: Health check failed - {health['error']}",
                        include_audio=False,
                        choom_name="System"
                    )
                else:
                    logger.info("Health check error during quiet period, suppressing alert")
                return

            services = health.get('services', {})
            issues = []

            # Optional services: only alert if they were previously connected
            # (i.e., intentionally running). Avatar is off by default.
            optional_services = {'avatar'}

            for service_name, service_info in services.items():
                if service_name in optional_services:
                    continue  # Don't alert on optional services being down
                if isinstance(service_info, dict):
                    status = service_info.get('status', 'unknown')
                    if status != 'connected':
                        issues.append(f"- {service_name}: {status}")

            if issues:
                if not is_quiet_period():
                    message = "System Alert: Service issues detected\n\n" + "\n".join(issues)
                    self.send_message_to_owner(message, include_audio=False, choom_name="System")
                    logger.warning(f"Health check found issues: {issues}")
                else:
                    logger.info(f"Health check issues during quiet period (suppressed): {issues}")
            else:
                logger.info("Health check: all services operational")

        except Exception as e:
            logger.error(f"Health check failed: {e}")

    def _nightly_doctor(self):
        """Run nightly diagnostics on execution traces and send report via Signal."""
        if not is_task_enabled("nightly_doctor"):
            logger.debug("Nightly doctor is disabled")
            return

        logger.info("Running nightly doctor diagnostics")

        try:
            report = run_diagnostics(lookback_days=1)
            logger.info(f"Nightly doctor report:\n{report}")

            # Always send the report (it's scheduled, user expects it)
            self.send_message_to_owner(
                report,
                include_audio=False,
                choom_name="System"
            )

        except Exception as e:
            logger.error(f"Nightly doctor failed: {e}")
            try:
                self.send_message_to_owner(
                    f"Nightly Doctor crashed: {e}",
                    include_audio=False,
                    choom_name="System"
                )
            except Exception:
                logger.error("Failed to send nightly doctor error notification")


# Singleton instance
_scheduler: Optional[ScheduledTaskManager] = None


def get_scheduler() -> ScheduledTaskManager:
    global _scheduler
    if _scheduler is None:
        _scheduler = ScheduledTaskManager()
    return _scheduler
