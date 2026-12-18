"""A background job's end (lib/background-jobs.ts, 2026-11-29) waits while Donny is talking with her,
instead of being dropped like her own wake-ups, and reads as news from the house, not her note.
Run: venv/bin/python -m unittest test_self_followup_from_job -v"""
import json, os, tempfile, unittest
from scheduler import ScheduledTaskManager as S


class FromJob(unittest.TestCase):
    def _mgr(self, root, active):
        mgr = S.__new__(S)
        mgr._SF_QUEUE_ROOT = root
        mgr.choom = type("C", (), {"is_user_active": staticmethod(lambda *_a, **_k: active[0])})()
        mgr.fired = []
        def fake_hb(task_id, choom_name, prompt, respect_quiet=False):
            mgr.fired.append(prompt)
            return True
        mgr._execute_custom_heartbeat = fake_hb
        mgr._sf_migrate_legacy_jsonl = lambda: None
        mgr._sf_cleanup_old_terminal = lambda: None
        return mgr

    def _seed(self, root, entry):
        d = os.path.join(root, "c1", "pending"); os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f"{entry['id']}.json"), "w") as fh: json.dump(entry, fh)

    def _bucket(self, root, bucket):
        d = os.path.join(root, "c1", bucket)
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def _entry(self, sid, **extra):
        return {"id": sid, "choom_id": "c1", "choom_name": "Eve", "prompt": "Your background job bj_1 finished.",
                "reason": "background job bj_1 ended", "trigger_at": "2020-01-01T01:00:00Z",
                "created_at": "2020-01-01T01:00:00Z", "consumed": False, "status": "pending", **extra}

    def test_waits_while_he_talks_with_her_then_fires(self):
        with tempfile.TemporaryDirectory() as root:
            active = [True]
            mgr = self._mgr(root, active)
            self._seed(root, self._entry("sf_j1", **{"from": "background_job"}))
            mgr._check_self_followups()
            self.assertEqual(mgr.fired, [])
            self.assertEqual(self._bucket(root, "pending"), ["sf_j1.json"])
            active[0] = False
            mgr._check_self_followups()
            self.assertEqual(len(mgr.fired), 1)
            self.assertEqual(self._bucket(root, "fired"), ["sf_j1.json"])
            prompt = mgr.fired[0]
            self.assertIn("[From the house: one of your background jobs just ended.", prompt)
            self.assertNotIn("You wrote this note", prompt)
            self.assertNotIn("ground yourself", prompt)
            self.assertIn("Your background job bj_1 finished.", prompt)

    def test_a_home_assistant_note_waits_too_and_reads_as_the_house(self):
        with tempfile.TemporaryDirectory() as root:
            active = [True]
            mgr = self._mgr(root, active)
            self._seed(root, self._entry("sf_h1", **{"from": "ha_note", "prompt": "Home Assistant left a note in your inbox."}))
            mgr._check_self_followups()
            self.assertEqual(mgr.fired, [])
            active[0] = False
            mgr._check_self_followups()
            self.assertEqual(len(mgr.fired), 1)
            prompt = mgr.fired[0]
            self.assertIn("[From the house: a Home Assistant automation just left a note in your inbox.", prompt)
            self.assertNotIn("You wrote this note", prompt)
            self.assertNotIn("ground yourself", prompt)

    def test_her_own_wake_ups_are_unchanged(self):
        with tempfile.TemporaryDirectory() as root:
            mgr = self._mgr(root, [True])
            self._seed(root, self._entry("sf_o1"))
            mgr._check_self_followups()
            # Claimed and handed to the heartbeat path, which skips it while he's active (as before).
            self.assertEqual(self._bucket(root, "fired"), ["sf_o1.json"])
            self.assertIn("You wrote this note", mgr.fired[0])
            self.assertIn("ground yourself", mgr.fired[0])


if __name__ == "__main__":
    unittest.main()
