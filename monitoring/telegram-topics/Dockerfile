# Tạo chủ đề Telegram cho cảnh báo (chạy 1 lần rồi thoát). Không dùng wget có sẵn trong
# image Alertmanager vì nó không kiểm chứng chỉ TLS mà URL Telegram lại chứa token.
FROM python:3.12-alpine
COPY topics.py /app/topics.py
ENTRYPOINT ["python", "-u", "/app/topics.py"]
