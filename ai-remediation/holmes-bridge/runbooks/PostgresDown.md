# PostgresDown — không kết nối được RDS

## Điều tra trước (chỉ đọc)
1. PromQL: `pg_up`.
2. LogQL: `{service="app", level="error"}` — ECONNREFUSED, ENOTFOUND, timeout, password authentication failed?

## Nguyên nhân thường gặp
- RDS dừng hoặc đang bảo trì. Security group đổi. Hết kết nối. Web vẫn ổn mà chỉ exporter lỗi: sai mật khẩu user giám sát.

## Hướng xử lý (người vận hành làm tay)
- Kiểm tra trạng thái RDS trên AWS. Đừng khởi động lại web khi database còn lỗi.
