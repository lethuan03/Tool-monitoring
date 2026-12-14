"""Chế độ gõ /ai mới phân tích: không gọi mạng, không gọi AI thật."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bridge  # noqa: E402
import ondemand  # noqa: E402

CHAT = "-100"
FIRING = {"status": "firing", "fingerprint": "f1", "startsAt": "2026-01-01T00:00:00Z",
          "labels": {"alertname": "PostgresDown", "severity": "critical", "nhom": "database"},
          "annotations": {"summary": "mất kết nối DB"}}


class OnDemandTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.makedirs(os.path.join(tmp.name, CHAT))
        for group, thread in (("web", 9), ("database", 10)):
            with open(os.path.join(tmp.name, CHAT, group), "w", encoding="utf-8") as f:
                f.write(str(thread))
        self.sent, self.prompts = [], []
        patches = {
            "TG_CHAT": CHAT, "TOPIC_DIR": tmp.name, "has_bedrock_creds": lambda: True,
            "tg_send": lambda text, reply_to=None, thread=None: self.sent.append((thread, text)),
            "run_holmes": lambda a, prompt=None, **kw: (self.prompts.append(prompt) or "RDS đang **tắt**", None),
        }
        for name, value in patches.items():
            self.addCleanup(setattr, bridge, name, getattr(bridge, name))
            setattr(bridge, name, value)
        bridge.chat_runs.clear()
        self.od = ondemand.OnDemand(bridge)
        self.od.alertmanager = "http://127.0.0.1:1"   # không có gì nghe: dùng cảnh báo đã nhận qua /alert

    def say(self, text, thread=10, chat=-100, **sender):
        msg = {"chat": {"id": chat}, "from": sender or {"id": 1}, "text": text, "message_id": 5}
        if thread:
            msg.update(message_thread_id=thread, is_topic_message=True)
        self.od.handle(msg)
        while not self.od.jobs.empty():
            self.od.answer(*self.od.jobs.get())

    def test_alert_alone_never_calls_ai(self):
        self.od.remember(FIRING)
        self.say("database sao vậy")                      # chưa mở phiên
        self.assertEqual((self.prompts, self.sent), ([], []))

    def test_ai_analyzes_the_alerts_of_that_topic_and_answers_there(self):
        self.od.remember(FIRING)
        self.say("/ai@AlertBot")
        self.assertIn("PostgresDown", self.prompts[0])
        self.assertEqual([t for t, _ in self.sent], [10, 10])
        self.assertIn("<b>tắt</b>", self.sent[-1][1])

    def test_follow_up_keeps_history_until_closed(self):
        self.od.remember(FIRING)
        self.say("/ai")
        self.say("sửa sao?")
        self.assertIn("RDS đang **tắt**", self.prompts[1])
        self.say("sửa sao?", thread=9)                    # chủ đề khác chưa mở phiên
        self.say("/ai off")
        self.say("còn đó không")
        self.assertEqual(len(self.prompts), 2)

    def test_topic_without_alerts_does_not_spend_on_bare_ai(self):
        self.od.remember(FIRING)
        self.say("/ai", thread=9)
        self.assertEqual(self.prompts, [])
        self.assertIn("chưa có cảnh báo", self.sent[0][1])

    def test_general_covers_every_group(self):
        self.od.remember(FIRING)
        self.say("/ai", thread=None)
        self.assertIn("PostgresDown", self.prompts[0])
        self.assertIsNone(self.sent[-1][0])

    def test_ignores_other_chats_bots_and_unlisted_users(self):
        self.od.remember(FIRING)
        self.say("/ai", chat=-999)
        self.say("/ai", id=2, is_bot=True)
        self.od.allowed = {"1"}
        self.say("/ai", id=3)
        self.assertEqual(self.prompts, [])

    def test_code_block_becomes_pre(self):
        self.assertEqual(ondemand.render(bridge, "chạy:\n```bash\ndocker ps <x>\n```"), "chạy:\n<pre>docker ps &lt;x&gt;</pre>")


class HolmesCommandTest(unittest.TestCase):
    def test_tool_cache_is_refreshed_on_every_run(self):
        seen = []
        self.addCleanup(setattr, bridge.subprocess, "run", bridge.subprocess.run)
        bridge.subprocess.run = lambda cmd, **kw: seen.append(cmd) or type("P", (), {"stdout": "", "stderr": "", "returncode": 1})()
        bridge.run_holmes({"labels": {}}, prompt="x")
        self.assertIn("--refresh-toolsets", seen[0])


if __name__ == "__main__":
    unittest.main()
