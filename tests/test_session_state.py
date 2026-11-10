import unittest
from pathlib import Path
from unittest import mock

from csm import common

FX = Path(__file__).parent / "fixtures"


def state(name, status="idle", waiting_for=None):
    live = [{"session_id": "sid", "status": status, "waiting_for": waiting_for}] if status else []
    with mock.patch.object(common, "find_session_file", return_value=FX / f"{name}.jsonl"), \
            mock.patch.object(common, "live_sessions", return_value=live):
        return common.session_state("sid")


class SessionStateTest(unittest.TestCase):
    def test_turn_done_after_assistant_text(self):
        s = state("turn_done")
        self.assertTrue(s["turn_done"])
        self.assertEqual(s["last_assistant_text"], "final answer")
        self.assertEqual(s["title"], "Fruit chat")
        self.assertEqual(s["last_user_ts"], "2026-01-01T00:00:00Z")
        self.assertEqual(s["status"], "idle")
        self.assertIsNone(s["pending"])
        self.assertFalse(state("turn_done", "busy")["turn_done"])

    def test_dialog_is_a_prompt_that_is_not_a_question(self):
        s = state("turn_done", "waiting", "dialog open")
        self.assertTrue(s["prompt_up"])
        self.assertTrue(s["dialog"])
        self.assertEqual(s["waiting_for"], "dialog open")
        for wf in ("permission prompt", "input needed", None):
            self.assertFalse(state("turn_done", "waiting", wf)["dialog"])
        self.assertFalse(state("turn_done", "idle", "dialog open")["dialog"])

    def test_offline_status(self):
        self.assertEqual(state("turn_done", None)["status"], "offline")

    def test_pending_question_parsed(self):
        s = state("pending_question", "waiting")
        self.assertEqual(s["pending"], {"kind": "question", "questions": [
            {"question": "사과 or 배?", "multiSelect": False, "options": ["사과", "배"]}]})
        self.assertTrue(s["prompt_up"])
        self.assertFalse(s["turn_done"])

    def test_question_not_pending_unless_waiting(self):
        # an open AskUserQuestion on an idle/busy/offline session is a stale leftover
        for status in ("idle", "busy", None):
            s = state("pending_question", status)
            self.assertIsNone(s["pending"], status)
            self.assertFalse(s["prompt_up"], status)

    def test_answered_question_not_pending(self):
        s = state("answered_question")
        self.assertIsNone(s["pending"])
        self.assertTrue(s["turn_done"])

    def test_pending_permission_only_while_waiting(self):
        s = state("pending_permission", "waiting")
        self.assertEqual(s["pending"]["kind"], "permission")
        self.assertEqual(s["pending"]["tool"], "Bash")
        self.assertEqual(s["pending"]["summary"], "Bash: rm -rf /tmp/" + "x" * 68)
        for status in ("busy", "idle", None):
            self.assertIsNone(state("pending_permission", status)["pending"], status)

    def test_meta_and_tool_result_user_entries_are_not_user_turns(self):
        s = state("meta_entries")
        self.assertEqual(s["last_user_ts"], "2026-01-01T00:00:00Z")
        self.assertEqual(s["last_assistant_text"], "done")
        self.assertTrue(s["turn_done"])

    def test_unknown_session(self):
        with mock.patch.object(common, "find_session_file", return_value=None), \
                mock.patch.object(common, "live_sessions", return_value=[]):
            s = common.session_state("nope")
        self.assertEqual(s["status"], "offline")
        self.assertIsNone(s["pending"])
        self.assertFalse(s["turn_done"])


class AnswerTest(unittest.TestCase):
    def run_answer(self, pending, answers, prompt_up=True, talkable=True):
        from csm import agent as agent_mod
        ag = agent_mod.Agent.__new__(agent_mod.Agent)
        ag.talkable = lambda sid: ("tok", Path("/x")) if talkable else (None, None)
        posted = []
        st = {"pending": pending, "prompt_up": prompt_up}
        with mock.patch.object(common, "session_state", return_value=st), \
                mock.patch.object(agent_mod.inbox, "post", lambda d, it: posted.append(it)):
            res = ag.answer("sid", answers)
        return res, posted

    def q(self, *multi):
        return {"kind": "question", "questions": [
            {"question": "q", "multiSelect": m, "options": ["a", "b", "c"]} for m in multi]}

    def keys(self, *k):
        return {"type": "keys", "keys": list(k)}

    def test_single_pick_is_its_digit(self):
        res, posted = self.run_answer(self.q(False), [{"picks": [1]}])
        self.assertEqual((res, posted), ({"ok": True}, [self.keys("2")]))

    def test_single_other_opens_field_then_types(self):
        _, posted = self.run_answer(self.q(False), [{"picks": [], "other": "kiwi"}])
        self.assertEqual(posted, [self.keys("4", "Pause"), {"type": "text", "text": "kiwi"}])

    def test_multi_toggles_then_tab_and_review_submit(self):
        _, posted = self.run_answer(self.q(True), [{"picks": [0, 2]}])
        self.assertEqual(posted, [self.keys("1", "3"), self.keys("Tab"), self.keys("Pause", "1")])

    def test_multi_other_is_one_ordered_plan(self):
        _, posted = self.run_answer(self.q(True), [{"picks": [0], "other": "kiwi"}])
        self.assertEqual(posted, [self.keys("1"), self.keys("4", "Pause"),
                                  {"type": "text", "text": "kiwi"},
                                  self.keys("Pause", "Down", "Up", "Enter", "Down", "Enter"),
                                  self.keys("Pause", "1")])

    def test_multi_question_plan(self):
        _, posted = self.run_answer(self.q(False, True),
                                    [{"picks": [2]}, {"picks": [0, 1]}])
        self.assertEqual(posted, [self.keys("3"), self.keys("Pause"), self.keys("1", "2"),
                                  self.keys("Tab"), self.keys("Pause", "1")])

    def test_answer_count_must_match(self):
        res, posted = self.run_answer(self.q(False, False), [{"picks": [0]}])
        self.assertEqual((res, posted), ({"ok": False, "error": "answer_count"}, []))

    def test_permission_yes_no(self):
        p = {"kind": "permission", "tool": "Bash", "summary": "Bash: ls"}
        self.assertEqual(self.run_answer(p, [{"picks": [0]}])[1], [self.keys("1")])
        self.assertEqual(self.run_answer(p, [{"picks": [1]}])[1], [self.keys("Esc")])

    def test_refusals(self):
        self.assertEqual(self.run_answer(self.q(False), [{"picks": [5]}])[0],
                         {"ok": False, "error": "bad_picks"})
        self.assertEqual(self.run_answer(self.q(False), [{"picks": []}])[0],
                         {"ok": False, "error": "bad_picks"})
        self.assertEqual(self.run_answer(None, [{"picks": [0]}])[0],
                         {"ok": False, "error": "nothing_pending"})
        res, posted = self.run_answer(self.q(False), [{"picks": [0]}], prompt_up=False)
        self.assertEqual((res, posted), ({"ok": False, "error": "no_prompt"}, []))
        self.assertEqual(self.run_answer(self.q(False), [{"picks": [0]}], talkable=False)[0],
                         {"ok": False, "error": "not_talkable"})


class SayTest(unittest.TestCase):
    def run_dismiss(self, status, waiting_for, talkable=True):
        from csm import agent as agent_mod
        ag = agent_mod.Agent.__new__(agent_mod.Agent)
        ag.talkable = lambda sid: ("tok", Path("/x")) if talkable else (None, None)
        posted = []
        live = [{"session_id": "sid", "status": status, "waiting_for": waiting_for}]
        with mock.patch.object(common, "live_sessions", return_value=live), \
                mock.patch.object(agent_mod.inbox, "post", lambda d, it: posted.append(it)):
            return ag.dismiss("sid"), posted

    def test_dismiss_closes_only_a_plain_dialog(self):
        self.assertEqual(self.run_dismiss("waiting", "dialog open"),
                         ({"ok": True}, [{"type": "keys", "keys": ["Esc"]}]))
        for st, wf in (("waiting", "permission prompt"), ("waiting", "input needed"),
                       ("idle", None), ("busy", None)):
            self.assertEqual(self.run_dismiss(st, wf), ({"ok": False, "error": "not_a_dialog"}, []))
        self.assertEqual(self.run_dismiss("waiting", "dialog open", talkable=False)[0],
                         {"ok": False, "error": "not_talkable"})

    def run_say(self, status, talkable=True, item=None):
        from csm import agent as agent_mod
        ag = agent_mod.Agent.__new__(agent_mod.Agent)
        ag.talkable = lambda sid: ("tok", Path("/x")) if talkable else (None, None)
        posted = []
        live = [{"session_id": "sid", "status": status}] if status else []
        with mock.patch.object(common, "live_sessions", return_value=live), \
                mock.patch.object(agent_mod.inbox, "post", lambda d, it: posted.append(it)):
            res = ag.say("sid", item or {"type": "text", "text": "hi"})
        return res, posted

    def test_say_refused_while_prompt_up(self):
        self.assertEqual(self.run_say("waiting"), ({"ok": False, "error": "prompt_up"}, []))

    def test_keys_refused_while_prompt_up(self):
        res, posted = self.run_say("waiting", item={"type": "keys", "keys": ["Esc"]})
        self.assertEqual((res, posted), ({"ok": False, "error": "prompt_up"}, []))

    def test_say_posts_when_idle_or_busy(self):
        for status in ("idle", "busy"):
            res, posted = self.run_say(status)
            self.assertEqual((res, posted), ({"ok": True}, [{"type": "text", "text": "hi"}]))

    def test_not_talkable_wins(self):
        self.assertEqual(self.run_say("waiting", talkable=False)[0],
                         {"ok": False, "error": "not_talkable"})


class TailTest(unittest.TestCase):
    def write(self, rows):
        import json, tempfile
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = Path(d.name) / "s.jsonl"
        p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        return p

    def state(self, p, status="waiting"):
        live = [{"session_id": "sid", "status": status}]
        with mock.patch.object(common, "find_session_file", return_value=p), \
                mock.patch.object(common, "live_sessions", return_value=live):
            return common.session_state("sid")

    def rows(self, filler):
        u = lambda ts, c: {"type": "user", "timestamp": ts, "message": {"role": "user", "content": c}}
        a = lambda ts, b: {"type": "assistant", "timestamp": ts, "message": {"role": "assistant", "content": b}}
        return ([{"type": "ai-title", "aiTitle": "T"}, u("t0", "old"),
                 a("t1", [{"type": "tool_use", "id": "orphan", "name": "Bash", "input": {"command": "x"}}])]
                + [a("t2", [{"type": "text", "text": "pad" * 50}]) for _ in range(filler)]
                + [u("t3", "latest"),
                   a("t4", [{"type": "tool_use", "id": "q", "name": "Bash", "input": {"command": "ls"}}])])

    def test_orphan_before_last_user_turn_is_not_pending(self):
        s = self.state(self.write(self.rows(0)))
        self.assertEqual(s["pending"]["summary"], "Bash: ls")
        self.assertEqual(s["last_user_ts"], "t3")
        self.assertTrue(s["prompt_up"])
        self.assertFalse(self.state(self.write(self.rows(0)), "idle")["prompt_up"])

    def test_reads_only_a_tail_window_and_grows_when_needed(self):
        p = self.write(self.rows(400))          # ~60KB of filler after the old turn
        from csm import scancache
        with mock.patch.object(common, "_TAIL_START", 2048), \
                mock.patch.object(scancache, "scan", return_value={"ai_title": "T"}):
            s = self.state(p)
        self.assertEqual(s["last_user_ts"], "t3")
        self.assertEqual(s["title"], "T")       # outside the tail: from the scan cache
        self.assertEqual(s["pending"]["tool"], "Bash")
        # tail window is bounded: the opened bytes stay far below the file when the turn is near the end
        reads = []
        real = Path.open

        def spy(self_, *a, **k):
            fh = real(self_, *a, **k)
            orig = fh.read
            fh.read = lambda *x: (lambda d: (reads.append(len(d)), d)[1])(orig(*x))
            return fh
        with mock.patch.object(common, "_TAIL_START", 2048), mock.patch.object(Path, "open", spy), \
                mock.patch.object(scancache, "scan", return_value={}):
            self.state(p)
        self.assertLess(reads[0], p.stat().st_size / 4)

    def test_no_user_turn_reads_whole_file(self):
        p = self.write([{"type": "assistant", "timestamp": "t", "message": {"role": "assistant",
                         "content": [{"type": "text", "text": "hi"}]}}] * 3)
        with mock.patch.object(common, "_TAIL_START", 16):
            self.assertEqual(self.state(p, "idle")["last_assistant_text"], "hi")


if __name__ == "__main__":
    unittest.main()
