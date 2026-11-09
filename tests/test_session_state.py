import unittest
from pathlib import Path
from unittest import mock

from csm import common

FX = Path(__file__).parent / "fixtures"


def state(name, status="idle"):
    live = [{"session_id": "sid", "status": status}] if status else []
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

    def test_offline_status(self):
        self.assertEqual(state("turn_done", None)["status"], "offline")

    def test_pending_question_parsed(self):
        s = state("pending_question")
        self.assertEqual(s["pending"], {"kind": "question", "questions": [
            {"question": "사과 or 배?", "multiSelect": False, "options": ["사과", "배"]}]})
        self.assertFalse(s["turn_done"])

    def test_answered_question_not_pending(self):
        s = state("answered_question")
        self.assertIsNone(s["pending"])
        self.assertTrue(s["turn_done"])

    def test_pending_permission_when_idle_with_open_tool_use(self):
        s = state("pending_permission")
        self.assertEqual(s["pending"]["kind"], "permission")
        self.assertEqual(s["pending"]["tool"], "Bash")
        self.assertEqual(s["pending"]["summary"], "Bash: rm -rf /tmp/" + "x" * 68)
        self.assertIsNone(state("pending_permission", "busy")["pending"])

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
    def run_answer(self, pending, picks, other=""):
        from csm import agent as agent_mod
        ag = agent_mod.Agent.__new__(agent_mod.Agent)
        ag.talkable = lambda sid: ("tok", Path("/x"))
        posted = []
        timers = []

        class T:
            def __init__(self, delay, fn, args):
                timers.append(args[1])

            def start(self):
                pass

        with mock.patch.object(common, "session_state", return_value={"pending": pending}), \
                mock.patch.object(agent_mod.inbox, "post", lambda d, it: posted.append(it)), \
                mock.patch.object(agent_mod.threading, "Timer", T):
            res = ag.answer("sid", picks, other)
        return res, posted, timers

    def q(self, multi=False):
        return {"kind": "question", "questions": [
            {"question": "q", "multiSelect": multi, "options": ["a", "b", "c"]}]}

    def test_single_pick_is_its_digit(self):
        res, posted, _ = self.run_answer(self.q(), [1])
        self.assertEqual((res, posted), ({"ok": True}, [{"type": "keys", "keys": ["2"]}]))

    def test_single_other_opens_field_then_types(self):
        _, posted, _ = self.run_answer(self.q(), [], "kiwi")
        self.assertEqual(posted, [{"type": "keys", "keys": ["4"]}, {"type": "text", "text": "kiwi"}])

    def test_multi_toggles_then_tab_submit(self):
        _, posted, _ = self.run_answer(self.q(True), [0, 2])
        self.assertEqual(posted, [{"type": "keys", "keys": ["1", "3"]},
                                  {"type": "keys", "keys": ["Tab", "1"]}])

    def test_multi_other_submits_on_a_later_tick(self):
        _, posted, later = self.run_answer(self.q(True), [0], "kiwi")
        self.assertEqual(posted[-1], {"type": "text", "text": "kiwi"})
        self.assertEqual(later[0]["keys"][-1], "1")

    def test_permission_yes_no(self):
        p = {"kind": "permission", "tool": "Bash", "summary": "Bash: ls"}
        self.assertEqual(self.run_answer(p, [0])[1], [{"type": "keys", "keys": ["1"]}])
        self.assertEqual(self.run_answer(p, [1])[1], [{"type": "keys", "keys": ["Esc"]}])

    def test_bad_input_and_nothing_pending(self):
        self.assertEqual(self.run_answer(self.q(), [5])[0], {"ok": False, "error": "bad_picks"})
        self.assertEqual(self.run_answer(self.q(), [])[0], {"ok": False, "error": "bad_picks"})
        self.assertEqual(self.run_answer(None, [0])[0], {"ok": False, "error": "nothing_pending"})


if __name__ == "__main__":
    unittest.main()
