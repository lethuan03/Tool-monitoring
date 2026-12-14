#!/usr/bin/env python3
"""Tạo chủ đề (topic) Telegram cho từng nhóm cảnh báo, chạy MỘT lần trước Alertmanager.

Mã chủ đề ghi vào <TELEGRAM_TOPIC_DIR>/<chat_id>/<nhóm>; Alertmanager và holmes-bridge đọc từ đó.
Nhóm chưa bật Topics, bot thiếu quyền "Manage Topics" hay mạng lỗi: bỏ qua, cảnh báo vẫn vào General.
Luôn thoát 0 để không bao giờ chặn Alertmanager khởi động.
"""
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

# Khoá = giá trị label "nhom" trong monitoring/prometheus/rules/alerts.yml
GROUPS = {
    "web": "🌐 Web Fresh Mart",
    "database": "🗄 Database",
    "maychu": "🖥 Máy chủ",
    "giamsat": "📡 Giám sát",
}
GONE = ("topic_id_invalid", "thread not found", "topic_deleted")


def clean(name):
    return "".join(c for c in os.environ.get(name, "") if c not in " \r\n\"'")


TOKEN = clean("TELEGRAM_BOT_TOKEN")
CHAT = clean("TELEGRAM_CHAT_ID")
API = (os.environ.get("TELEGRAM_API_URL") or "https://api.telegram.org").rstrip("/")


def call(method, body):
    """(kết quả, "") khi được, (None, lý do) khi lỗi. Không bao giờ in URL vì URL chứa token."""
    req = urllib.request.Request(f"{API}/bot{TOKEN}/{method}", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r).get("result"), ""
    except urllib.error.HTTPError as e:
        try:
            return None, str(json.load(e).get("description") or e.code)
        except ValueError:
            return None, f"HTTP {e.code}"
    except Exception as e:  # mạng lỗi, trả về không phải JSON
        return None, f"không gọi được Telegram ({type(e).__name__})"


def ensure(directory, group, title):
    path = directory / group
    old = path.read_text().strip() if path.exists() else ""
    if old.isdigit():
        # Chủ đề bị xoá tay thì tin gửi vào đó sẽ mất: hỏi lại, mất rồi thì tạo mới
        _, error = call("editForumTopic", {"chat_id": CHAT, "message_thread_id": int(old), "name": title})
        if not any(mark in error.lower() for mark in GONE):
            print(f"Chủ đề {title}: dùng lại (mã {old})")
            return
        path.unlink()
    result, error = call("createForumTopic", {"chat_id": CHAT, "name": title})
    if not result:
        print(f"Chủ đề {title}: không tạo được ({error}) -> cảnh báo nhóm này vào General")
        return
    path.write_text(str(result["message_thread_id"]))
    print(f"Chủ đề {title}: đã tạo (mã {result['message_thread_id']})")


def main():
    if not (TOKEN and CHAT):
        print("Chưa có TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID: không tạo chủ đề")
        return
    directory = Path(os.environ.get("TELEGRAM_TOPIC_DIR") or "/topics") / CHAT
    directory.mkdir(parents=True, exist_ok=True)
    for group, title in GROUPS.items():
        ensure(directory, group, title)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # ổ đĩa chỉ đọc... vẫn không được chặn Alertmanager
        print(f"Không chia được chủ đề ({type(e).__name__}): cảnh báo vào General")
