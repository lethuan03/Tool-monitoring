"""Báo lỗi CI lên Telegram: log đã tải -> lọc -> xếp nhóm -> gửi vào chủ đề (topic) của nhóm đó.

Chỉ đọc log và nhắn tin: không gọi AI, không có nút bấm, không ghi gì lên GitHub. Bật bằng GATE_CI_CHAT_ID
(nhóm Telegram đã bật Topics, bot là quản trị viên có quyền quản lý chủ đề).
"""
import datetime
import json
import logging
import os
import urllib.error

import ai
import logfilter
import views
from chat import AI_CLOSE_WORDS, AI_OPEN_WORDS

log = logging.getLogger("merge-gate")

MAX_PER_TICK = 8        # tối đa tin gửi mỗi vòng (Telegram giới hạn tin trong nhóm)
MAX_QUEUE = 50
MAX_TRIES = 20
MAX_AGE = 86400         # log của lần chạy xong quá 1 ngày thì không báo nữa (tránh dồn tin khi tải bù)
MAX_LOG_BYTES = 2_000_000
RECENT_PER_GROUP = 5     # số lần CI hỏng gần nhất của mỗi nhóm lỗi đưa cho AI khi chat trong chủ đề
TALK_IDLE = 900          # chủ đề im lặng quá 15 phút thì AI quên hội thoại cũ
TALK_TURNS = 6
DEEP_ENTRIES = 2          # chỉ các lần hỏng mới nhất được đính kèm log đầy đủ và code (tiết kiệm token)
CODE_MAX = 5000           # ký tự mỗi file code
CODE_WINDOW = 40          # số dòng trước/sau dòng lỗi


ANALYZE_REQUEST = ("Phân tích giúp mình lỗi mới nhất (mục cuối trong danh sách; nếu mình đang trả lời một tin lỗi cụ thể thì "
                   "phân tích lỗi đó): hỏng ở đâu, vì sao, sửa thế nào.")
CI_HELP = """<b>Lệnh trong chủ đề lỗi CI/CD</b>
/ai (hoặc /ai start) — phân tích lỗi mới nhất; chưa có lỗi thì mở phiên chat
/ai &lt;câu hỏi&gt; — hỏi luôn
/ai off (hoặc /end) — đóng phiên, quên hội thoại
/help — xem lệnh"""
HERE = os.path.dirname(os.path.abspath(__file__))
CODE_SUFFIXES = (".js", ".ejs", ".json", ".yml", ".yaml", ".sh", ".sql", ".py", ".md", "Dockerfile")
SKIP_DIRS = ("backup/", "node_modules/", "public/vendor/", "seed/", "docs/")
MAX_LISTED = 300


class CiReportMixin:
    """Dùng chung self.cfg, self.state, self.tg, self.clock, self.save của Gate."""

    def queue_ci_reports(self, saved):
        if not self.cfg["ci_chat"]:
            return
        queue = self.state["ci_reports"]
        waiting = {item["log"] for item in queue}
        queue.extend({"log": path, "tries": 0} for path in saved if path not in waiting)
        del queue[:-MAX_QUEUE]

    def send_ci_reports(self):
        queue = self.state["ci_reports"]
        sent = 0
        for item in list(queue):
            if sent >= MAX_PER_TICK:
                break
            outcome = self.report_one(item["log"])
            if outcome == "retry":  # Telegram đang lỗi: để vòng sau, không dồn tiếp
                item["tries"] += 1
                if item["tries"] >= MAX_TRIES:
                    queue.remove(item)
                break
            queue.remove(item)
            sent += outcome == "sent"
        if sent or queue:
            self.save()

    def report_one(self, log_path):
        """'sent' | 'skip' | 'retry'."""
        try:
            with open(log_path[:-len(".log")] + ".json", encoding="utf-8") as f:
                meta = json.load(f)
            with open(log_path, encoding="utf-8", errors="replace") as f:
                text = f.read(MAX_LOG_BYTES)
            finished = datetime.datetime.fromisoformat(str(meta.get("completed_at")).replace("Z", "+00:00")).timestamp()
            if self.clock() - finished > MAX_AGE:
                return "skip"
            analysis = logfilter.analyze(text, meta)
        except (OSError, ValueError, TypeError) as e:
            log.warning("Không đọc được log CI để báo: %s", type(e).__name__)
            return "skip"
        if not self.post_ci(analysis["group"], views.ci_failure(self.cfg, meta, analysis)):
            return "retry"
        recent = self.state["ci_recent"].setdefault(analysis["group"], [])
        recent.append({"branch": str(meta.get("branch"))[:100], "commit": str(meta.get("commit"))[:7], "job": str(meta.get("job"))[:100],
                       "step": analysis["step"][:120], "reason": analysis["reason"], "log_khong_tin_cay": analysis["excerpt"][:2800],
                       "fork": bool(meta.get("head_repo") and meta["head_repo"] != self.cfg["repo"]),
                       "sha": str(meta.get("code_ref", meta.get("commit")) or ""), "log": log_path})
        del recent[:-RECENT_PER_GROUP]
        return "sent"

    def post_ci(self, group, text):
        chat = self.cfg["ci_chat"]
        thread = self.topic_for(chat, group)
        message_id = self.tg.send(text, chat=chat, thread=thread)
        if message_id is None and thread and "thread" in (self.tg.last_error or "").lower():
            self.state["topics"].pop(f"{chat}:{group}", None)  # chủ đề đã bị xoá: tạo lại 1 lần
            thread = self.topic_for(chat, group)
            message_id = self.tg.send(text, chat=chat, thread=thread)
        return message_id is not None

    def topic_for(self, chat, group):
        """Mã chủ đề của nhóm lỗi, tạo nếu chưa có. None = gửi tin thường (nhóm chưa bật Topics hoặc bot thiếu quyền)."""
        key = f"{chat}:{group}"
        if key in self.state["topics"]:
            return self.state["topics"][key]
        if key in self.topic_failed:
            return None
        emoji, title = logfilter.GROUPS[group]
        thread = self.tg.create_topic(chat, f"{emoji} {title}")
        if thread is None:
            if self.tg.last_error:  # Telegram trả lỗi (không phải mất mạng): không thử lại từng tin
                self.topic_failed.add(key)  # chỉ nhớ trong phiên chạy: sửa quyền xong khởi động lại là thử lại
                log.warning("Không tạo được chủ đề '%s' (nhóm đã bật Topics chưa, bot có quyền quản lý chủ đề chưa?)", title)
            return None
        self.state["topics"][key] = thread
        self.save()
        return thread

    # ------------------------------------------------ chat AI trong chủ đề
    def ci_authorized(self, user):
        """Chỉ người trong GATE_APPROVER_IDS; không khai báo thì chỉ chủ chat riêng (id người = GATE_TELEGRAM_CHAT_ID)."""
        if self.cfg["approvers"]:
            return str(user) in self.cfg["approvers"]
        return not self.cfg["tg_chat"].startswith("-") and str(user) == self.cfg["tg_chat"]

    def ci_talk(self, msg, chat_id, user, text):
        """Tin trong một chủ đề của nhóm báo lỗi CI = câu hỏi cho AI về nhóm lỗi đó. AI chỉ trả lời chữ, không chạy gì."""
        thread = msg.get("message_thread_id")
        group = next((k.split(":", 1)[1] for k, v in self.state["topics"].items() if v == thread and k.startswith(f"{chat_id}:")), None)
        if not text or group is None or not self.ci_authorized(user):
            return

        def say(answer):
            return self.tg.send(answer, chat=chat_id, thread=thread)

        now = self.clock()
        talk = self.state["ci_talk"].get(group)
        if talk and now - talk["last"] > TALK_IDLE:
            talk = None
        parts = text.split(maxsplit=1)
        command = parts[0].split("@")[0].lower()  # trong nhóm: /ai@ten_bot
        word = parts[1].lower() if len(parts) > 1 else ""
        analyze_now = False
        if command in ("/help", "/start"):
            return say(CI_HELP)
        if command == "/end" or (command == "/ai" and word in AI_CLOSE_WORDS):
            self.state["ci_talk"].pop(group, None)
            self.save()
            return say("Đã xoá trí nhớ cuộc trò chuyện của chủ đề này.")
        if command == "/ai":
            if word and word not in AI_OPEN_WORDS:
                text = parts[1]  # "/ai câu hỏi": hỏi luôn
            elif self.cfg["ai"] != "off" and self.state["ci_recent"].get(group):
                text, analyze_now = ANALYZE_REQUEST, True  # "/ai" trơn: phân tích ngay lỗi mới nhất của chủ đề
            elif self.cfg["ai"] != "off":
                # phiên còn hạn thì giữ trí nhớ; mở phiên không gọi AI nên không tính lượt
                self.state["ci_talk"][group] = {"last": now, "history": talk["history"] if talk else []}
                self.save()
                return say("💬 Đã mở phiên chat cho chủ đề này, cứ nhắn câu hỏi. Mỗi câu hỏi gọi AI (tính phí). "
                           f"/ai off để xoá trí nhớ; im lặng {TALK_IDLE // 60} phút cũng tự quên.")
        elif text.startswith("/"):
            return
        if self.cfg["ai"] == "off":
            return say("AI đang tắt (GATE_AI=off).")
        self.state["chat_calls"] = [t for t in self.state["chat_calls"] if now - t < 86400]
        if len(self.state["chat_calls"]) >= self.cfg["max_chats"]:
            return say(f"Đã hết {self.cfg['max_chats']} tin chat AI trong 24 giờ.")
        # chủ đề chưa có lỗi nào thì lấy các lỗi gần nhất của chủ đề khác; vẫn không có thì chat bình thường
        recent = self.state["ci_recent"].get(group) or [e for items in self.state["ci_recent"].values() for e in items[-1:]]
        talk = talk or {"last": now, "history": []}
        quoted = ((msg.get("reply_to_message") or {}).get("text") or "")
        self.state["chat_calls"].append(now)  # tính lượt trước khi gọi
        talk["last"] = now
        self.state["ci_talk"][group] = talk
        self.save()
        if analyze_now:  # đọc log và code mất một lúc: báo trước để người hỏi không tưởng bot đứng
            say("🔎 Để mình xem log và code của lỗi mới nhất, đợi chút nhé…")
        try:
            ref = next((e["sha"] for e in reversed(recent) if e.get("sha")), self.cfg["base"])
            answer = ai.ci_chat(self.model, talk["history"], self.ci_context(recent), text, quoted,
                                knowledge=self.knowledge(), files=self.repo_files(ref),
                                read=lambda path: self.read_repo_file(path, ref))
        except ai.AIError as e:
            return say(f"⚠️ AI không trả lời được: {views.esc(str(e)[:300])}")
        talk["history"] = (talk["history"] + [{"u": text[:400], "a": answer[:1500]}])[-TALK_TURNS:]
        self.save()
        say("🤖 " + views.chat_reply(answer))

    def knowledge(self):
        """Bản đồ hệ thống (knowledge.md cạnh file này) để AI hiểu quan hệ giữa các phần."""
        try:
            with open(os.path.join(HERE, "knowledge.md"), encoding="utf-8") as f:
                return f.read()[:8000]
        except OSError:
            return ""

    def repo_files(self, ref):
        """Các file AI được xin đọc: mã nguồn và cấu hình; bỏ ảnh, bản sao lưu, thư viện, file bí mật."""
        try:
            paths = self.tree(ref)
        except (urllib.error.URLError, OSError, ValueError, KeyError):
            return []
        return [p for p in paths if p.endswith(CODE_SUFFIXES) and not p.startswith(SKIP_DIRS)
                and not p.endswith("package-lock.json") and logfilter._wanted_ref(p)][:MAX_LISTED]

    def read_repo_file(self, path, ref):
        try:
            return self.read_file(path, ref)
        except (urllib.error.URLError, OSError, ValueError, KeyError):
            return ""

    def ci_context(self, recent):
        """Các lần CI hỏng gần nhất cho AI. Mới nhất được đính thêm log đầy đủ của step hỏng và code các file bị nhắc tới."""
        out = []
        for i, entry in enumerate(recent):
            item = {k: v for k, v in entry.items() if k not in ("log", "sha")}
            if i >= len(recent) - DEEP_ENTRIES:
                full = self.read_full_log(entry.get("log"))
                if full:
                    item["log_day_du_khong_tin_cay"] = full
                code = self.read_code(entry, full or entry.get("log_khong_tin_cay", ""))
                if code:
                    item["code_tai_commit"] = code
            out.append(item)
        return json.dumps(out, ensure_ascii=False)

    def read_full_log(self, path):
        try:
            folder = os.path.realpath(self.cfg["github"]["out_dir"])
            real = os.path.realpath(path or "")
            if not path or os.path.commonpath([folder, real]) != folder:  # chỉ đọc trong thư mục log CI
                return ""
            with open(real, encoding="utf-8", errors="replace") as f:
                return logfilter.full_text(f.read(MAX_LOG_BYTES))
        except (OSError, ValueError, TypeError):
            return ""

    def read_code(self, entry, log_text):
        """Code (chỉ đọc từ GitHub, đúng commit hỏng) của file được nhắc trong log. Lỗi tải thì bỏ qua file đó."""
        code = {}
        if not entry.get("sha"):
            return code
        for path, line in logfilter.code_refs(log_text):
            try:
                lines = self.read_file(path, entry["sha"]).splitlines()
            except (urllib.error.URLError, OSError, ValueError, KeyError):
                continue
            start = max(0, (line or 1) - 1 - CODE_WINDOW) if line else 0
            window = [f"{n}: {text[:200]}" for n, text in enumerate(lines[start:start + 2 * CODE_WINDOW + 1], start + 1)]
            code[path] = "\n".join(window)[:CODE_MAX]
        return code
