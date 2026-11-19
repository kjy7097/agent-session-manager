import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from csm import herdr

FX = Path(__file__).parent / "fixtures" / "herdr"


def fixture(name):
    return json.loads((FX / f"agent_list_{name}.json").read_text())["result"]


def proc(obj, rc=0, to="stdout"):
    out = json.dumps(obj).encode()
    return subprocess.CompletedProcess([], rc, out if to == "stdout" else b"",
                                       out if to == "stderr" else b"")


class ParseTest(unittest.TestCase):
    def test_question_blocked_carries_the_claude_session_id(self):
        [a] = herdr.parse_agents(fixture("question_blocked"), "")
        self.assertEqual(a["status"], "blocked")
        self.assertEqual(a["agent"], "claude")
        self.assertEqual(a["pane_id"], "w1:p1")
        self.assertEqual(a["session_id"], "d7856def-9130-430e-9a76-83237161ea92")
        self.assertEqual(a["cwd"], "/tmp/herdr-test")
        self.assertFalse(a["launch_pending"])

    def test_trust_prompt_is_blocked_before_any_session_exists(self):
        [a] = herdr.parse_agents(fixture("trust_blocked"), "work")
        self.assertEqual(a["status"], "blocked")
        self.assertIsNone(a["session_id"])
        self.assertTrue(a["launch_pending"])
        self.assertEqual(a["session"], "work")

    def test_idle_and_junk_rows(self):
        [a] = herdr.parse_agents(fixture("idle"))
        self.assertEqual(a["status"], "idle")
        self.assertEqual(herdr.parse_agents({"agents": [None, {"agent": "x"}]}), [])
        self.assertEqual(herdr.parse_agents({}), [])


class CallTest(unittest.TestCase):
    def run_with(self, result):
        with mock.patch.object(herdr.subprocess, "run", return_value=result) as run:
            return herdr.call("/bin/herdr", Path("/s/herdr.sock"), "agent", "list"), run

    def test_result_and_env(self):
        with mock.patch.dict(os.environ, {"HERDR_SESSION": "other", "HERDR_ENV": "1"}):
            res, run = self.run_with(proc({"id": "x", "result": {"agents": []}}))
        self.assertEqual(res, {"agents": []})
        env = run.call_args.kwargs["env"]
        self.assertEqual(env["HERDR_SOCKET_PATH"], str(Path("/s/herdr.sock")))
        self.assertNotIn("HERDR_SESSION", env)
        self.assertNotIn("HERDR_ENV", env)

    def test_server_not_running(self):
        err = {"id": "x", "error": {"code": "server_not_running", "message": "no server"}}
        with self.assertRaises(herdr.HerdrError) as cm:
            self.run_with(proc(err, rc=1))
        self.assertEqual(cm.exception.code, "server_not_running")
        with self.assertRaises(herdr.HerdrError) as cm:   # wait/timeout errors use stderr
            self.run_with(proc(err, rc=1, to="stderr"))
        self.assertEqual(cm.exception.code, "server_not_running")

    def test_garbage_timeout_and_missing_binary(self):
        with self.assertRaises(herdr.HerdrError) as cm:
            self.run_with(subprocess.CompletedProcess([], 2, b"usage: ...", b""))
        self.assertEqual(cm.exception.code, "bad_output")
        for exc, code in ((subprocess.TimeoutExpired("herdr", 5), "timeout"),
                          (FileNotFoundError("herdr"), "exec_failed")):
            with mock.patch.object(herdr.subprocess, "run", side_effect=exc), \
                    self.assertRaises(herdr.HerdrError) as cm:
                herdr.call("/bin/herdr", Path("/s"), "agent", "list")
            self.assertEqual(cm.exception.code, code)


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "herdr"

    def tearDown(self):
        self.tmp.cleanup()

    def test_config_dir_override_and_xdg(self):
        self.assertEqual(herdr.config_dir("/x/herdr"), Path("/x/herdr"))
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "/xdg"}):
            self.assertEqual(herdr.config_dir(), Path("/xdg") / "herdr")

    @unittest.skipIf(herdr.IS_WIN, "Unix sockets")
    def test_unix_sockets_need_a_socket_file(self):
        self.assertEqual(herdr.socket_paths(self.dir), [])     # never ran herdr
        (self.dir / "sessions" / "work").mkdir(parents=True)
        (self.dir / "sessions" / "idle").mkdir(parents=True)
        self.assertEqual(herdr.socket_paths(self.dir), [])     # no server up
        (self.dir / "herdr.sock").touch()
        (self.dir / "sessions" / "work" / "herdr.sock").touch()
        self.assertEqual(herdr.socket_paths(self.dir),
                         [("", self.dir / "herdr.sock"),
                          ("work", self.dir / "sessions" / "work" / "herdr.sock")])

    def test_binary_override_must_exist(self):
        self.assertIsNone(herdr.find_binary(str(self.dir / "nope")))
        self.dir.mkdir()
        exe = self.dir / "herdr"
        exe.touch()
        self.assertEqual(herdr.find_binary(str(exe)), str(exe))

    def test_binary_found_off_path(self):
        exe = self.dir / ".local" / "bin" / ("herdr.exe" if herdr.IS_WIN else "herdr")
        # only this one exists, whatever is installed on the test machine
        with mock.patch.object(herdr.shutil, "which", return_value=None), \
                mock.patch.object(herdr.Path, "home", return_value=self.dir), \
                mock.patch.object(herdr.Path, "is_file", lambda p: p == exe), \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.dir / "none")}):
            self.assertEqual(herdr.find_binary(), str(exe))


def row(status, pane="w1:p1"):
    return {"session": "", "pane_id": pane, "agent": "claude", "name": "", "cwd": "/p",
            "session_id": "sid", "status": status}


class TrackerTest(unittest.TestCase):
    def feed(self, t, statuses, pane="w1:p1", start=0):
        for i, s in enumerate(statuses):
            t.observe([row(s, pane)] if s else [], start + i * 5)

    def test_change_needs_two_polls(self):
        t = herdr.Tracker()
        self.feed(t, ["idle", "idle", "blocked", "blocked", "idle", "idle"])
        self.assertEqual([(e["from"], e["to"]) for e in t.events],
                         [(None, "idle"), ("idle", "blocked"), ("blocked", "idle")])
        blocked = t.events[1]
        self.assertEqual(blocked["at"], 10)       # first seen, not confirmed
        self.assertEqual(blocked["session_id"], "sid")
        self.assertEqual(t.since(1), t.events[1:])

    def test_flicker_is_not_a_change(self):
        t = herdr.Tracker()
        self.feed(t, ["idle", "idle", "blocked", "idle", "unknown", "idle"])
        self.assertEqual([e["to"] for e in t.events], ["idle"])

    def test_since_follows_the_live_status(self):
        t = herdr.Tracker()
        self.feed(t, ["idle", "idle"])
        [r] = t.observe([row("blocked")], 10)
        self.assertEqual(r["since"], 10)          # candidate's own start
        [r] = t.observe([row("idle")], 15)
        self.assertEqual(r["since"], 0)           # back to the confirmed one

    def test_closed_pane_is_gone(self):
        t = herdr.Tracker()
        self.feed(t, ["working", "working", None])
        self.assertEqual(t.events[-1]["to"], "gone")
        self.assertEqual(t.panes, {})

    def test_event_buffer_is_bounded(self):
        t = herdr.Tracker()
        with mock.patch.object(herdr, "MAX_EVENTS", 3):
            self.feed(t, ["idle", "idle", "working", "working", "idle", "idle",
                          "working", "working"])
        self.assertEqual([e["seq"] for e in t.events], [2, 3, 4])


class WatcherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cdir = Path(self.tmp.name)
        (self.cdir / "herdr.sock").touch()
        (self.cdir / "sessions" / "dead").mkdir(parents=True)
        (self.cdir / "sessions" / "dead" / "herdr.sock").touch()
        self.w = herdr.Watcher({"herdr": {"configDir": str(self.cdir)}})
        self.w._versions["/bin/herdr"] = "0.9.5"

    def tearDown(self):
        self.tmp.cleanup()

    def poll(self, call, binary="/bin/herdr", now=0):
        with mock.patch.object(herdr, "find_binary", return_value=binary), \
                mock.patch.object(herdr, "call", side_effect=call):
            return self.w.poll(now)

    def test_not_installed(self):
        self.assertEqual(self.poll(None, binary=None), herdr.POLL_MISSING)
        self.assertFalse(self.w.status()["installed"])
        self.assertEqual(self.w.summary(), {"installed": False, "running": False,
                                            "agents": 0, "blocked": 0})

    def test_running_with_a_blocked_agent_and_a_dead_session(self):
        def call(binary, sock, *args):
            if sock.parent.name == "dead":
                raise herdr.HerdrError(herdr.NOT_RUNNING)
            return fixture("question_blocked")
        self.assertEqual(self.poll(call), herdr.POLL_RUNNING)
        st = self.w.status()
        self.assertTrue(st["running"])
        self.assertEqual(st["version"], "0.9.5")
        self.assertEqual(st["sessions"], [{"name": "", "ok": True, "agents": 1}])
        self.assertEqual(self.w.summary()["blocked"], 1)
        self.poll(call, now=5)
        self.assertEqual([e["to"] for e in self.w.events(0)["events"]], ["blocked"])

    @unittest.skipIf(herdr.IS_WIN, "Unix sockets")
    def test_stopped_server_and_broken_session(self):
        def call(binary, sock, *args):
            raise herdr.HerdrError(herdr.NOT_RUNNING if sock.parent.name == "dead" else "timeout")
        self.assertEqual(self.poll(call), herdr.POLL_STOPPED)
        st = self.w.status()
        self.assertTrue(st["installed"])
        self.assertFalse(st["running"])
        self.assertEqual(st["sessions"], [{"name": "", "ok": False, "error": "timeout"}])

    def test_disabled_never_starts(self):
        w = herdr.Watcher({"herdr": {"enabled": False}})
        with mock.patch.object(herdr.threading, "Thread") as th:
            w.start()
        th.assert_not_called()
        self.assertFalse(w.status()["enabled"])


if __name__ == "__main__":
    unittest.main()
