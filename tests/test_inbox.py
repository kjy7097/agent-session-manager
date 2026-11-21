import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from csm import agent as agent_mod, common, inbox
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

    def test_pause_key_waits_in_order_without_typing(self):
        d = inbox.inbox_dir(self.log, "tok")
        inbox.post(d, {"type": "text", "text": "x"})
        inbox.post(d, {"type": "keys", "keys": ["Down", "Pause", "Enter"]})
        inbox.post(d, {"type": "text", "text": "y"})
        events = []
        inbox.pump(d, 1, lambda t: events.append(("w", t)),
                   sleep=lambda s: events.append(("s", s)))
        self.assertEqual([e for e in events if e[0] == "w"],
                         [("w", "\x1b[200~x\x1b[201~"), ("w", "\r"), ("w", "\x1b[B"),
                          ("w", "\r"), ("w", "\x1b[200~y\x1b[201~"), ("w", "\r")])
        i = events.index(("w", "\x1b[B"))
        self.assertEqual(events[i + 2], ("s", inbox.PAUSE))     # the pause sits between Down and Enter
        self.assertEqual(events[i + 3], ("w", "\r"))
        self.assertLessEqual(inbox.PAUSE, 1.0)

    def test_long_plan_keeps_launcher_alive(self):
        d = inbox.inbox_dir(self.log, "tok")
        for _ in range(30):                       # 30 * 0.6s of pauses = 18s > 10s limit
            inbox.post(d, {"type": "keys", "keys": ["Pause"]})
        now = [1000.0]
        alive = []

        def sleep(s):
            now[0] += s
            alive.append(inbox.is_alive(d))

        with mock.patch.object(inbox.time, "time", lambda: now[0]), \
                mock.patch.object(inbox.time, "monotonic", lambda: now[0]):
            inbox.pump(d, 1, lambda t: None, sleep=sleep)
        self.assertGreater(now[0] - 1000.0, 10.0)
        self.assertTrue(alive and all(alive))

    def test_pump_holds_items_until_applied(self):
        d = inbox.inbox_dir(self.log, "tok")
        inbox.post(d, {"type": "text", "text": "later"})
        out = []
        inbox.pump(d, 1, out.append, sleep=lambda s: None, apply=False)
        self.assertEqual(out, [])
        self.assertEqual(len(inbox.take(d)), 1)

    def test_pacer_limits_pump_to_once_per_interval(self):
        now = [100.0]
        p = inbox.Pacer(1.0, clock=lambda: now[0])
        self.assertTrue(p.due())
        now[0] += 0.2
        self.assertFalse(p.due())
        now[0] += 0.7
        self.assertFalse(p.due())
        now[0] += 0.2
        self.assertTrue(p.due())


LIVE = {"session_id": "NEW", "bridge_session_id": "br1", "cwd": "/x",
        "started_at": int(time.time() * 1000)}


class LaunchStatusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Path(self.tmp.name)
        self.agent = Agent({"secret": "x", "claudePath": "claude", "logDir": self.tmp.name})
        agent_mod._launches.clear()
        agent_mod._procs.clear()
        self.addCleanup(agent_mod._launches.clear)
        self.addCleanup(agent_mod._procs.clear)
        for name, ret in (("live_sessions", [LIVE]), ("set_session_account", None),
                          ("set_session_name", None)):
            pt = mock.patch.object(common, name, return_value=ret)
            pt.start()
            self.addCleanup(pt.stop)

    def write(self, tok, **kw):
        rec = {"cwd": "/x", "account": None, "name": "", "user_name": "", "resume_id": "",
               "fork": False, "timeout": 45, "started": time.time(), "state": "spawning",
               "url": None, "error": None}
        rec.update(kw)
        f = self.log / f"{tok}.launch.json"
        f.write_text(json.dumps(rec))
        return f

    def test_resolves_and_persists_session_id_and_launcher_pid(self):
        f = self.write("tok")
        agent_mod._launches["tok"] = json.loads(f.read_text())
        agent_mod._procs["tok"] = SimpleNamespace(pid=4242)
        r = self.agent.launch_status("tok")
        self.assertEqual((r["state"], r["session_id"], r["launcher_pid"]), ("ready", "NEW", 4242))
        saved = json.loads(f.read_text())
        self.assertEqual((saved["state"], saved["session_id"], saved["launcher_pid"]),
                         ("ready", "NEW", 4242))

    def test_talkable_reresolves_ready_record_with_live_launcher(self):
        f = self.write("tok", state="ready", url="u")
        inbox.heartbeat(inbox.inbox_dir(self.log, "tok"), 1)
        tok, d = self.agent.talkable("NEW")
        self.assertEqual(tok, "tok")
        self.assertEqual(json.loads(f.read_text())["session_id"], "NEW")

    def test_stale_ready_record_is_not_bound_or_failed(self):
        f = self.write("old", state="ready", url="u", started=time.time() - 9999)
        before = f.read_text()
        self.assertEqual(self.agent.talkable("NEW"), (None, None))
        self.assertEqual(f.read_text(), before)
        agent_mod._launches["old"] = json.loads(before)
        self.assertEqual(self.agent.launch_status("old")["state"], "ready")
        self.assertEqual(agent_mod._launches["old"]["state"], "ready")

    def test_ready_record_never_turns_failed_when_unresolvable(self):
        self.write("tok", state="ready", url="u", started=time.time() - 9999)
        inbox.heartbeat(inbox.inbox_dir(self.log, "tok"), 1)
        common.live_sessions.return_value = []
        self.assertEqual(self.agent.talkable("NEW"), (None, None))
        self.assertEqual(self.agent.launch_status("tok")["state"], "ready")

    def test_an_unwatched_launch_stops_holding_off_updates(self):
        # nobody polled it, so it never left "spawning"
        agent_mod._launches["tok"] = {"state": "spawning", "started": 1000.0, "timeout": 45}
        self.assertTrue(Agent._spawning(now=1030.0))
        self.assertFalse(Agent._spawning(now=1000.0 + 45 + 61))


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
