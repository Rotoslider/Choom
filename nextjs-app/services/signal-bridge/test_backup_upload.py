"""The daily Drive backup survives a dropped connection (2026-10-30).

The 5 AM backup died 28 s into the 2.6 GB dev.db upload with "[Errno 32]
Broken pipe" (also Oct 14): the client library doesn't retry a chunk whose
connection drops, and the job stopped at the first error, so the small files
after dev.db were never sent either. Run:
venv/bin/python -m unittest test_backup_upload -v
"""
import io
import os
import sqlite3
import tarfile
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httplib2
from googleapiclient.errors import HttpError

import backup_crypto
import google_client
import scheduler
from google_client import GoogleClient, UPLOAD_RESUME_WAITS

DONE = {"id": "f1", "name": "dev-2026-10-30.db", "webViewLink": "", "size": "9"}


class FakeConn:
    def __init__(self):
        self.closed = 0

    def close(self):
        self.closed += 1


class FakeRequest:
    """files().create(...): each next_chunk() gives the next outcome."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0
        self.conn = FakeConn()
        self.http = mock.Mock(http=mock.Mock(connections={"https:www.googleapis.com": self.conn}))

    def next_chunk(self, num_retries=0):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def http_error(status):
    return HttpError(httplib2.Response({"status": status}), b"{}")


def plain_seal(path, folder):
    """Stands in for encryption in the tests that are about uploading."""
    sealed = Path(folder) / (Path(path).name + ".age")
    sealed.write_bytes(Path(path).read_bytes())
    return sealed


class UploadResumes(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.write(fd, b"sqlite...")
        os.close(fd)
        self.client = GoogleClient.__new__(GoogleClient)  # no OAuth in tests
        self.client.drive_service = mock.Mock()
        sleep = mock.patch.object(google_client.time, "sleep")
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)
        self.addCleanup(os.unlink, self.path)

    def upload(self, outcomes):
        self.request = FakeRequest(outcomes)
        self.client.drive_service.files.return_value.create.return_value = self.request
        return self.client.upload_to_drive(self.path, "folder", "dev-2026-10-30.db")

    def test_a_broken_pipe_resumes_on_a_fresh_connection(self):
        result = self.upload([BrokenPipeError(32, "Broken pipe"), (None, DONE)])
        self.assertEqual(result["id"], "f1")
        self.assertEqual(self.request.calls, 2)
        self.sleep.assert_called_once_with(UPLOAD_RESUME_WAITS[0])
        self.assertEqual(self.request.conn.closed, 1)

    def test_server_errors_resume_too(self):
        result = self.upload([http_error(503), ConnectionResetError(54, "reset"), (None, DONE)])
        self.assertEqual(result["id"], "f1")
        self.assertEqual(self.sleep.call_count, 2)

    def test_progress_starts_the_count_over(self):
        drops = [BrokenPipeError(32, "Broken pipe")] * len(UPLOAD_RESUME_WAITS)
        progress = (mock.Mock(progress=lambda: 0.5), None)
        result = self.upload(drops + [progress] + drops + [(None, DONE)])
        self.assertEqual(result["id"], "f1")

    def test_gives_up_after_the_last_wait(self):
        drops = [BrokenPipeError(32, "Broken pipe")] * (len(UPLOAD_RESUME_WAITS) + 1)
        with self.assertRaises(BrokenPipeError):
            self.upload(drops)
        self.assertEqual(self.sleep.call_count, len(UPLOAD_RESUME_WAITS))

    def test_a_real_refusal_is_not_retried(self):
        self.assertIsNone(self.upload([http_error(403)]))  # e.g. Drive quota full
        self.sleep.assert_not_called()
        with self.assertRaises(ValueError):
            self.upload([ValueError("bad body")])
        self.sleep.assert_not_called()


class BackupJobKeepsGoing(unittest.TestCase):
    def test_one_failed_file_does_not_stop_the_rest_and_the_owner_hears_which(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            (root / "data/reference-images").mkdir(parents=True)
            (root / "data/reference-images/face.png").write_bytes(b"png")
            dev, mem = root / "dev.db", root / "memories.db"
            dev.write_bytes(b"d")
            mem.write_bytes(b"m")

            uploaded = []

            def upload_to_drive(path, folder_id, name):
                if name.startswith("dev-"):
                    raise BrokenPipeError(32, "Broken pipe")
                uploaded.append(name.split("-20")[0])
                return {"id": name}

            google = mock.Mock(creds=None)
            google.upload_to_drive.side_effect = upload_to_drive
            m = scheduler.ScheduledTaskManager.__new__(scheduler.ScheduledTaskManager)
            m._create_local_snapshot = lambda: {"dev.db": dev, "memories.db": mem}
            m._get_or_create_backup_folder = lambda g: "folder"
            m._rotate_backups = mock.Mock()
            m._encrypt_for_drive = plain_seal
            m.send_message_to_owner = mock.Mock()
            with mock.patch.object(scheduler, "get_google_client", return_value=google), \
                    mock.patch.object(scheduler, "is_task_enabled", return_value=True), \
                    mock.patch.object(scheduler.backup_crypto, "not_ready", return_value=""), \
                    mock.patch.object(scheduler, "VOICES_ROOT", str(root)), \
                    mock.patch.object(scheduler, "VAULT_DATA", str(root / "vault")), \
                    mock.patch.object(scheduler, "APP_ROOT", str(root)):
                m._backup_databases()

        self.assertEqual(uploaded, ["memories", "config-bundle", "reference-images"])
        m.send_message_to_owner.assert_called_once()
        text = m.send_message_to_owner.call_args[0][0]
        self.assertIn("dev.db ([Errno 32] Broken pipe) did not reach Google Drive", text)
        self.assertIn("The rest uploaded.", text)
        self.assertIn("data/backups/daily/", text)
        m._rotate_backups.assert_called()




def fake_drive(limit, usage, files):
    """A Drive with a quota and one folder of backups (oldest first); records deletes."""
    g = mock.Mock()
    state = {"usage": usage, "deleted": []}
    by_id = {f["id"]: f for f in files}

    def about_execute():
        q = {"usage": str(state["usage"])}
        if limit is not None:
            q["limit"] = str(limit)
        return {"storageQuota": q}

    def delete(fileId):
        state["deleted"].append(by_id[fileId]["name"])
        state["usage"] -= int(by_id[fileId]["size"])
        return mock.Mock(execute=lambda: None)

    g.drive_service.about.return_value.get.return_value.execute.side_effect = about_execute
    g.drive_service.files.return_value.list.return_value.execute.side_effect = (
        lambda: {"files": [f for f in files if f["name"] not in state["deleted"]]})
    g.drive_service.files.return_value.delete.side_effect = delete
    return g, state


def backups(prefix, days, size):
    return [{"id": f"{prefix}{d}", "name": f"{prefix}2026-{d}.db", "size": str(size)} for d in days]


class DriveRoom(unittest.TestCase):
    def manager(self):
        return scheduler.ScheduledTaskManager.__new__(scheduler.ScheduledTaskManager)

    def test_keeps_three_copies(self):
        self.assertEqual(scheduler.ScheduledTaskManager.DRIVE_BACKUPS_KEEP, 3)

    def test_nothing_is_deleted_when_it_fits(self):
        g, state = fake_drive(18_250_000_000, 10_000_000_000, backups("dev-", ["11-30", "12-01", "12-02"], 2_730_000_000))
        self.manager()._make_room_on_drive(g, "folder", "dev-", 2_740_000_000)
        self.assertEqual(state["deleted"], [])

    def test_the_dec_3_full_drive_frees_the_oldest_copy_first(self):
        # 2026-12-03: 15.89 of 18.25 GB used, five dev.db copies, the new one 2.74 GB.
        five = backups("dev-", ["11-28", "11-29", "11-30", "12-01", "12-02"], 2_720_000_000)
        g, state = fake_drive(18_250_000_000, 15_890_000_000, five)
        self.manager()._make_room_on_drive(g, "folder", "dev-", 2_740_000_000)
        self.assertEqual(state["deleted"], ["dev-2026-11-28.db"])

    def test_never_leaves_fewer_than_two_old_copies(self):
        g, state = fake_drive(10_000, 9_990, backups("dev-", ["11-30", "12-01", "12-02"], 100))
        self.manager()._make_room_on_drive(g, "folder", "dev-", 5_000)
        self.assertEqual(state["deleted"], ["dev-2026-11-30.db"])

    def test_only_files_of_that_backup_are_touched(self):
        files = backups("memories-", ["11-28"], 10_000_000_000) + backups("dev-", ["11-29", "11-30", "12-01"], 1)
        g, state = fake_drive(18_250_000_000, 18_000_000_000, files)
        self.manager()._make_room_on_drive(g, "folder", "dev-", 2_740_000_000)
        self.assertNotIn("memories-2026-11-28.db", state["deleted"])

    def test_unknown_or_unlimited_space_deletes_nothing(self):
        g, state = fake_drive(None, 15_890_000_000, backups("dev-", ["11-28", "11-29", "11-30"], 2_700_000_000))
        self.manager()._make_room_on_drive(g, "folder", "dev-", 2_740_000_000)
        self.assertEqual(state["deleted"], [])
        broken = mock.Mock()
        broken.drive_service.about.side_effect = RuntimeError("offline")
        self.manager()._make_room_on_drive(broken, "folder", "dev-", 1)  # no exception

    def test_a_full_drive_is_named_in_the_message_and_rotation_keeps_three(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            dev, mem = root / "dev.db", root / "memories.db"
            dev.write_bytes(b"d" * 5000)
            mem.write_bytes(b"m")
            google, _ = fake_drive(2_000_000_000, 1_999_999_000, [])
            google.creds = None
            google.upload_to_drive.side_effect = lambda path, folder, name: None if name.startswith("dev-") else {"id": name}
            m = self.manager()
            m._create_local_snapshot = lambda: {"dev.db": dev, "memories.db": mem}
            m._get_or_create_backup_folder = lambda g: "folder"
            m._rotate_backups = mock.Mock()
            m._encrypt_for_drive = plain_seal
            m.send_message_to_owner = mock.Mock()
            with mock.patch.object(scheduler, "get_google_client", return_value=google), \
                    mock.patch.object(scheduler, "is_task_enabled", return_value=True), \
                    mock.patch.object(scheduler.backup_crypto, "not_ready", return_value=""), \
                    mock.patch.object(scheduler, "VOICES_ROOT", str(root)), \
                    mock.patch.object(scheduler, "VAULT_DATA", str(root / "vault")), \
                    mock.patch.object(scheduler, "APP_ROOT", str(root)):
                m._backup_databases()
        text = m.send_message_to_owner.call_args[0][0]
        self.assertIn("dev.db (Google Drive is full: 0.0 GB free, it needs 0.0 GB) did not reach Google Drive", text)
        self.assertEqual({c.args[3] for c in m._rotate_backups.call_args_list}, {3})


AGE = backup_crypto.age_binary()


@unittest.skipUnless(AGE and backup_crypto.age_binary("age-keygen"), "age isn't installed")
class BackupsAreEncrypted(unittest.TestCase):
    """Nothing goes to Google Drive in the clear (2026-12-10): Donny's memories, chats,
    API keys and pictures were readable by Google and by anyone in the account."""

    def setUp(self):
        self.keys = tempfile.TemporaryDirectory()
        keys = Path(self.keys.name)
        subprocess.run([backup_crypto.age_binary("age-keygen"), "-o", str(keys / "key.txt")], check=True, capture_output=True)
        public = subprocess.run([backup_crypto.age_binary("age-keygen"), "-y", str(keys / "key.txt")],
                                check=True, capture_output=True, text=True).stdout
        (keys / "recipients.txt").write_text(public)
        env = mock.patch.dict(os.environ, {"CHOOM_BACKUP_KEY_DIR": str(keys)})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self.keys.cleanup)

    def run_backup(self, root):
        dev, mem = root / "dev.db", root / "memories.db"
        dev.write_bytes(b"SQLite format 3\x00 Donny's chats " * 1000)
        mem.write_bytes(b"SQLite format 3\x00 her memories " * 1000)
        (root / ".env").write_text("SECRET_KEY=do-not-show-google\n")
        (root / "data/reference-images").mkdir(parents=True)
        (root / "data/reference-images/face.png").write_bytes(b"png")
        (root / "voices-drama3").mkdir()
        (root / "voices-drama3/eve.wav").write_bytes(b"RIFF her voice")
        (root / "vault").mkdir()
        with sqlite3.connect(root / "vault/db.sqlite3") as db:
            db.execute("create table ciphers (data text)")
            db.execute("insert into ciphers values ('2.encrypted-item')")
        (root / "vault/rsa_key.pem").write_text("-----BEGIN PRIVATE KEY-----")
        (root / "vault/icon_cache").mkdir()
        sent = {}

        def upload_to_drive(path, folder_id, name):
            sent[name] = Path(path).read_bytes()
            return {"id": name}

        google = mock.Mock(creds=None)
        google.upload_to_drive.side_effect = upload_to_drive
        m = scheduler.ScheduledTaskManager.__new__(scheduler.ScheduledTaskManager)
        m._create_local_snapshot = lambda: {"dev.db": dev, "memories.db": mem}
        m._get_or_create_backup_folder = lambda g: "folder"
        m._rotate_backups = mock.Mock()
        m._make_room_on_drive = mock.Mock()
        m.send_message_to_owner = mock.Mock()
        with mock.patch.object(scheduler, "get_google_client", return_value=google), \
                mock.patch.object(scheduler, "is_task_enabled", return_value=True), \
                mock.patch.object(scheduler, "VOICES_ROOT", str(root)), \
                mock.patch.object(scheduler, "VAULT_DATA", str(root / "vault")), \
                mock.patch.object(scheduler, "APP_ROOT", str(root)):
            m._backup_databases()
        return m, sent

    def open_with_key(self, data):
        with tempfile.NamedTemporaryFile() as f:
            f.write(data)
            f.flush()
            return subprocess.run([AGE, "-d", "-i", str(Path(self.keys.name) / "key.txt"), f.name],
                                  check=True, capture_output=True).stdout

    def test_every_file_goes_up_encrypted_and_opens_with_the_key(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            m, sent = self.run_backup(root)
            self.assertEqual(sorted(n.split("-20")[0] for n in sent),
                             ["config-bundle", "dev", "memories", "reference-images", "vaultwarden", "voice-references"])
            for name, data in sent.items():
                self.assertTrue(name.endswith(".age"), name)
                self.assertTrue(data.startswith(b"age-encryption.org/v1"), name)
                for secret in (b"Donny's chats", b"her memories", b"do-not-show-google", b"SQLite format", b"RIFF",
                               b"BEGIN PRIVATE KEY", b"encrypted-item"):
                    self.assertNotIn(secret, data, name)
            dev = next(d for n, d in sent.items() if n.startswith("dev-"))
            self.assertEqual(self.open_with_key(dev), (root / "dev.db").read_bytes())
            vault = next(d for n, d in sent.items() if n.startswith("vaultwarden-"))
            with tarfile.open(fileobj=io.BytesIO(self.open_with_key(vault))) as tar:
                self.assertEqual(sorted(tar.getnames()), ["vaultwarden/db.sqlite3", "vaultwarden/rsa_key.pem"])
                with tempfile.TemporaryDirectory() as out:
                    tar.extractall(out, filter="data")
                    with sqlite3.connect(Path(out) / "vaultwarden/db.sqlite3") as db:
                        self.assertEqual(db.execute("select data from ciphers").fetchall(), [("2.encrypted-item",)])
            m.send_message_to_owner.assert_not_called()

    def test_no_public_key_means_nothing_is_uploaded_and_he_hears_why(self):
        (Path(self.keys.name) / "recipients.txt").unlink()
        with tempfile.TemporaryDirectory() as root:
            m, sent = self.run_backup(Path(root))
        self.assertEqual(sent, {})
        text = m.send_message_to_owner.call_args[0][0]
        self.assertIn("Backup not sent to Google Drive", text)
        self.assertIn("Nothing was uploaded unencrypted", text)

    def test_no_age_tool_means_nothing_is_uploaded(self):
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(backup_crypto, "age_binary", return_value=None):
            m, sent = self.run_backup(Path(root))
        self.assertEqual(sent, {})
        self.assertIn("age encryption tool", m.send_message_to_owner.call_args[0][0])

    def test_a_public_key_without_its_private_key_is_caught_before_upload(self):
        other = subprocess.run([backup_crypto.age_binary("age-keygen")], check=True, capture_output=True, text=True).stdout
        public = next(line.split(": ", 1)[1] for line in other.splitlines() if line.startswith("# public key: "))
        (Path(self.keys.name) / "recipients.txt").write_text(public + "\n")
        with tempfile.TemporaryDirectory() as root:
            m, sent = self.run_backup(Path(root))
        self.assertEqual(sent, {})
        text = m.send_message_to_owner.call_args[0][0]
        self.assertIn("not encrypted, so not sent", text)
        self.assertIn("doesn't open with", text)

    def test_without_the_private_key_here_it_still_encrypts(self):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / "memories.db"
            src.write_bytes(b"her memories")
            moved = Path(self.keys.name) / "key.txt"
            data = moved.read_bytes()
            moved.unlink()
            sealed = backup_crypto.encrypt(src, folder)
            moved.write_bytes(data)
            self.assertEqual(self.open_with_key(sealed.read_bytes()), b"her memories")

    def test_selfie_archives_are_encrypted_too(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            (root / "selfies_eve").mkdir()
            (root / "selfies_eve/one.png").write_bytes(b"a private picture")
            sent = {}
            google = mock.Mock()
            google.upload_to_drive.side_effect = lambda path, folder, name: sent.setdefault(name, Path(path).read_bytes()) and {"id": name}
            m = scheduler.ScheduledTaskManager.__new__(scheduler.ScheduledTaskManager)
            m._get_or_create_backup_folder = lambda g, *a, **k: "folder"
            m._rotate_backups = mock.Mock()
            m.send_message_to_owner = mock.Mock()
            with mock.patch.object(scheduler, "get_google_client", return_value=google), \
                    mock.patch.object(scheduler, "is_task_enabled", return_value=True), \
                    mock.patch.object(scheduler, "WORKSPACE_ROOT", str(root)), \
                    mock.patch.object(scheduler, "APP_ROOT", str(root)):
                m._backup_selfies()
        (name, data), = sent.items()
        self.assertTrue(name.startswith("selfies_eve-") and name.endswith(".tar.gz.age"), name)
        self.assertTrue(data.startswith(b"age-encryption.org/v1"))
        m.send_message_to_owner.assert_not_called()


if __name__ == "__main__":
    unittest.main()
