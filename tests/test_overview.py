import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from csm import common, scancache


def transcript(path: Path, cwd: str, title: str, mtime: float):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [{"type": "ai-title", "aiTitle": title},
             {"type": "user", "cwd": cwd, "timestamp": "2026-01-01T00:00:00Z",
              "message": {"role": "user", "content": "hi"}}]
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    os.utime(path, (mtime, mtime))


class OverviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        env = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        scancache._caches.clear()
        self.addCleanup(scancache._caches.clear)
        proj = self.home / "projects"
        transcript(proj / "a" / "old.jsonl", "/w/a", "Old", 100)
        transcript(proj / "a" / "mid.jsonl", "/w/a", "Mid", 200)
        transcript(proj / "b" / "new.jsonl", "/w/b", "New", 300)
        self.live = []
        p = mock.patch.object(common, "live_sessions", side_effect=lambda: list(self.live))
        p.start()
        self.addCleanup(p.stop)

    def test_recent_is_newest_first_across_folders(self):
        rows = common.list_recent(2)
        self.assertEqual([(r["session_id"], r["cwd"], r["title"]) for r in rows],
                         [("new", "/w/b", "New"), ("mid", "/w/a", "Mid")])
        self.assertFalse(rows[0]["is_live"])
        self.assertNotIn("status", rows[0])

    def test_recent_marks_what_runs_and_uses_the_users_name(self):
        self.live = [{"session_id": "mid", "cwd": "/w/a", "status": "waiting",
                      "waiting_for": "permission prompt", "bridge_session_id": "session_X"}]
        common.set_session_name("mid", "내 이름")
        mid = next(r for r in common.list_recent(5) if r["session_id"] == "mid")
        self.assertTrue(mid["is_live"])
        self.assertEqual((mid["status"], mid["waiting_for"], mid["title"]),
                         ("waiting", "permission prompt", "내 이름"))
        self.assertEqual(mid["bridge_url"], "https://claude.ai/code/session_X")

    def test_live_lists_every_running_session(self):
        self.live = [{"session_id": "old", "cwd": "/w/a", "status": "busy", "started_at": 5000,
                      "updated_at": 0, "bridge_session_id": None},
                     # just opened: no transcript yet
                     {"session_id": "fresh", "cwd": "/w/c", "status": "idle", "started_at": 9000,
                      "updated_at": 1_800_000_000_000, "bridge_session_id": "session_F"},
                     {"session_id": None, "cwd": "/w/x", "status": "idle"}]
        rows = common.list_live()
        self.assertEqual([r["session_id"] for r in rows], ["fresh", "old"])
        fresh, old = rows
        self.assertEqual((fresh["cwd"], fresh["status"], fresh["msg_count"]), ("/w/c", "idle", 0))
        self.assertEqual(fresh["bridge_url"], "https://claude.ai/code/session_F")
        self.assertEqual((old["title"], old["status"], old["started_at"]), ("Old", "busy", 5.0))
        self.assertIsNone(old["bridge_url"])
        self.assertTrue(all(r["is_live"] for r in rows))

    def test_folder_listing_carries_the_live_status(self):
        self.live = [{"session_id": "mid", "cwd": "/w/a", "status": "idle", "waiting_for": None}]
        with mock.patch.object(common, "_realpath", side_effect=lambda p: p):
            rows = common.list_sessions_for_cwd("/w/a")
        self.assertEqual([(r["session_id"], r.get("status")) for r in rows],
                         [("mid", "idle"), ("old", None)])


if __name__ == "__main__":
    unittest.main()
