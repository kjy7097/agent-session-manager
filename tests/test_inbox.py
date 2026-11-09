import json
import tempfile
import time
import unittest
from pathlib import Path

from csm import inbox
from csm.agent import Agent


class InboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Path(self.tmp.name)

    def test_post_take_roundtrip_in_order(self):
        d = inbox.inbox_dir(self.log, "tok")
        self.assertEqual(d, self.log / "inbox" / "tok")
        items = [{"type": "text", "text": str(i)} for i in range(3)]
        for it in items:
            inbox.post(d, it)
        self.assertEqual(inbox.take(d), items)
        self.assertEqual(list(d.iterdir()), [])

    def test_take_ignores_tmp_files(self):
        d = inbox.inbox_dir(self.log, "tok")
        d.mkdir(parents=True)
        (d / "1-abc.json.tmp").write_text('{"type":"text","text":"x"}')
        self.assertEqual(inbox.take(d), [])
        self.assertTrue((d / "1-abc.json.tmp").exists())

    def test_heartbeat_staleness(self):
        d = inbox.inbox_dir(self.log, "tok")
        self.assertFalse(inbox.is_alive(d))
        inbox.heartbeat(d, 123)
        self.assertTrue(inbox.is_alive(d))
        (d / "alive.json").write_text(json.dumps({"pid": 123, "ts": time.time() - 11}))
        self.assertFalse(inbox.is_alive(d))

    def test_pump_types_text_as_paste_then_enter_and_keys(self):
        d = inbox.inbox_dir(self.log, "tok")
        inbox.post(d, {"type": "text", "text": "hi"})
        inbox.post(d, {"type": "keys", "keys": ["Down", "Enter", "2"]})
        out, pauses = [], []
        inbox.pump(d, 1, out.append, sleep=pauses.append)
        self.assertEqual(out, ["\x1b[200~hi\x1b[201~", "\r", "\x1b[B", "\r", "2"])
        self.assertIn(0.5, pauses)
        self.assertEqual(pauses.count(0.15), 3)
        self.assertTrue(inbox.is_alive(d))

    def test_pump_holds_items_until_applied(self):
        d = inbox.inbox_dir(self.log, "tok")
        inbox.post(d, {"type": "text", "text": "later"})
        out = []
        inbox.pump(d, 1, out.append, sleep=lambda s: None, apply=False)
        self.assertEqual(out, [])
        self.assertEqual(len(inbox.take(d)), 1)


class TalkableTest(unittest.TestCase):
    def test_talkable_finds_resolved_record(self):
        with tempfile.TemporaryDirectory() as t:
            agent = Agent({"secret": "x", "claudePath": "claude", "logDir": t})
            (Path(t) / "tok.launch.json").write_text(json.dumps(
                {"state": "ready", "session_id": "S1", "cwd": "/x", "started": 0}))
            inbox.heartbeat(inbox.inbox_dir(Path(t), "tok"), 1)
            tok, d = agent.talkable("S1")
            self.assertEqual((tok, d), ("tok", inbox.inbox_dir(Path(t), "tok")))
            self.assertEqual(agent.talkable("S2"), (None, None))
            self.assertEqual(agent.say("S2", {"type": "text", "text": "x"}),
                             {"ok": False, "error": "not_talkable"})
            self.assertEqual(agent.say("S1", {"type": "text", "text": "x"}), {"ok": True})
            self.assertEqual(len(inbox.take(d)), 1)

    def test_dead_launcher_is_not_talkable(self):
        with tempfile.TemporaryDirectory() as t:
            agent = Agent({"secret": "x", "claudePath": "claude", "logDir": t})
            (Path(t) / "tok.launch.json").write_text(json.dumps(
                {"state": "ready", "session_id": "S1"}))
            self.assertEqual(agent.talkable("S1"), (None, None))


if __name__ == "__main__":
    unittest.main()
