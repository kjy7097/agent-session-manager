import json
import unittest
from unittest import mock

from csm import common, notify, waits
from csm.herdr import parse_agents

from tests.test_herdr import fixture

SID = "d7856def-9130-430e-9a76-83237161ea92"


def live(sid, status="idle", waiting_for=None, bridge=None):
    return {"session_id": sid, "status": status, "waiting_for": waiting_for,
            "bridge_session_id": bridge, "cwd": "/w/proj"}


class RowsTest(unittest.TestCase):
    def test_a_claude_session_in_herdr_is_reported_once_as_its_pane(self):
        r = waits.rows(parse_agents(fixture("question_blocked")),
                       [live(SID, "waiting", "input needed"), live("other", "waiting", "permission prompt")])
        self.assertEqual([x["key"] for x in r], ["herdr::w1:p1", "claude:other"])
        self.assertEqual([x["status"] for x in r], ["blocked", "blocked"])
        self.assertEqual(r[1]["waiting_for"], "permission prompt")

    def test_bridged_and_idle(self):
        r = waits.rows(parse_agents(fixture("question_blocked")),
                       [live(SID, "waiting", bridge="session_x"), live("rc", "busy", bridge="b")])
        self.assertTrue(r[0]["bridged"])           # the pane's session is on Remote Control
        self.assertEqual(r[1]["status"], "busy")
        self.assertTrue(r[1]["bridged"])

    def test_trust_prompt_has_no_session(self):
        [r] = waits.rows(parse_agents(fixture("trust_blocked")), [])
        self.assertEqual(r["status"], "blocked")
        self.assertIsNone(r["session_id"])
        self.assertFalse(r["bridged"])


class FeedTest(unittest.TestCase):
    def test_feed_reports_confirmed_blocks(self):
        herdr_w = mock.Mock()
        herdr_w.status.return_value = {"agents": [], "checked_at": 1}
        w = waits.Waits(herdr_w)
        seq = [[live("a", "busy")], [live("a", "busy")],
               [live("a", "waiting", "input needed")], [live("a", "waiting", "input needed")]]
        for i, ls in enumerate(seq):
            with mock.patch.object(common, "live_sessions", return_value=ls):
                w.poll(i * 5)
        f = w.feed(1)
        self.assertEqual(f["boot"], waits.BOOT)
        [e] = f["events"]
        self.assertEqual((e["from"], e["to"], e["key"], e["at"]), ("busy", "blocked", "claude:a", 10))
        self.assertNotIn("baseline", e)
        self.assertEqual([b["key"] for b in f["blocked"]], ["claude:a"])
        self.assertTrue(w.feed(0)["events"][0]["baseline"])

    def test_prompts_open_before_the_agent_started_are_baseline(self):
        # herdr answers a poll later than the pid files: its pane must still
        # count as already open
        herdr_w = mock.Mock()
        pane = parse_agents(fixture("trust_blocked"))
        herdr_w.status.side_effect = [{"agents": [], "checked_at": 0}, {"agents": pane, "checked_at": 1},
                                      {"agents": pane, "checked_at": 2}, {"agents": pane, "checked_at": 3}]
        w = waits.Waits(herdr_w)
        with mock.patch.object(common, "live_sessions",
                               return_value=[live("a", "waiting", "dialog open")]):
            for i in range(4):
                w.poll(i * 5)
        evs = w.feed(0)["events"]
        self.assertEqual([e["key"] for e in evs], ["claude:a", "herdr::w1:p1"])
        self.assertTrue(all(e.get("baseline") for e in evs))


def ev(seq, to="blocked", **kw):
    return dict({"seq": seq, "key": f"claude:s{seq}", "to": to, "from": "idle", "source": "claude", "agent": "claude",
                 "cwd": "/w/proj", "session_id": "abcdef1234", "waiting_for": "permission prompt",
                 "bridged": False}, **kw)


class NotifierTest(unittest.TestCase):
    def setUp(self):
        self.feeds = {}
        self.idles = {}
        self.sent = []
        self.n = notify.Notifier({"clickUrl": "http://c/"},
                                 lambda: [{"id": "mac", "name": "jy-macmini"}],
                                 lambda mid, since: self.feeds[mid](since),
                                 lambda mid: self.idles.get(mid),
                                 lambda msg, click: self.sent.append((msg, click)))

    def feed(self, boot, seq, events):
        self.feeds["mac"] = lambda since: {"boot": boot, "seq": seq,
                                           "events": [e for e in events if e["seq"] > since]}

    def test_first_contact_and_agent_restart_do_not_replay(self):
        self.feed("b1", 3, [ev(1), ev(2), ev(3)])
        self.assertEqual(self.n.tick(), 0)
        self.feed("b1", 4, [ev(1), ev(4)])
        self.assertEqual(self.n.tick(), 1)
        self.feed("b2", 2, [ev(1), ev(2)])        # agent restarted
        self.assertEqual(self.n.tick(), 0)
        self.feed("b2", 3, [ev(3)])
        self.assertEqual(self.n.tick(), 1)
        self.assertEqual(self.n.cursor["mac"], ("b2", 3))

    def test_only_unbridged_blocks(self):
        self.feed("b", 0, [])
        self.n.tick()
        self.feed("b", 3, [ev(1, to="idle"), ev(2, bridged=True), ev(3)])
        self.assertEqual(self.n.tick(), 1)
        msg, click = self.sent[0]
        self.assertEqual(msg, {"title": "jy-macmini · claude 승인 요청",
                               "message": "proj · abcdef12"})
        self.assertEqual(click, "http://c/")

    def test_quiet_while_the_user_is_at_that_machine(self):
        self.feed("b", 0, [])
        self.n.tick()
        self.idles["mac"] = 5
        self.feed("b", 1, [ev(1)])
        self.assertEqual(self.n.tick(), 0)
        self.idles["mac"] = 900
        self.feed("b", 2, [ev(1), ev(2)])
        self.assertEqual(self.n.tick(), 1)        # ev(1) is past, not resent

    def test_unreachable_agent_and_failed_send(self):
        def boom(since):
            raise OSError("down")
        self.feeds["mac"] = boom
        self.assertEqual(self.n.tick(), 0)
        self.feed("b", 0, [])
        self.n.tick()
        self.n.send = mock.Mock(side_effect=OSError("ntfy down"))
        self.feed("b", 1, [ev(1)])
        self.assertEqual(self.n.tick(), 0)

    def test_baseline_and_cooldown(self):
        self.feed("b", 0, [])
        self.n.tick()
        same = "herdr::w1:p1"
        self.feed("b", 2, [ev(1, baseline=True), ev(2, key=same)])
        self.assertEqual(self.n.tick(), 1)
        self.feed("b", 3, [ev(3, key=same)])       # flicker back within a minute
        self.assertEqual(self.n.tick(), 0)
        self.n.last["mac/" + same] -= notify.COOLDOWN
        self.feed("b", 4, [ev(4, key=same)])
        self.assertEqual(self.n.tick(), 1)

    def test_herdr_message(self):
        m = notify.message("jy-macmini", ev(1, source="herdr", herdr_session="", pane_id="w2:p1",
                                            name="untrusted", cwd="C:\\Users\\x\\proj"))
        self.assertEqual(m, {"title": "jy-macmini · claude 응답 대기",
                             "message": "proj · herdr w2:p1 (untrusted)"})


class SendTest(unittest.TestCase):
    def test_posts_json_to_ntfy(self):
        with mock.patch.object(notify.urllib.request, "urlopen") as op:
            notify.send_ntfy({"url": "http://n:2586/", "topic": "t", "token": "tk"},
                             {"title": "T", "message": "M"}, "http://c/")
        req = op.call_args.args[0]
        self.assertEqual(req.full_url, "http://n:2586/")
        self.assertEqual(req.get_header("Authorization"), "Bearer tk")
        body = json.loads(req.data)
        self.assertEqual((body["topic"], body["title"], body["message"], body["click"]),
                         ("t", "T", "M", "http://c/"))


if __name__ == "__main__":
    unittest.main()
