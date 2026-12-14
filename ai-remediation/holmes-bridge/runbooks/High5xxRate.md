# High5xxRate — hơn 5% request của khách bị lỗi 5xx

## Điều tra trước (chỉ đọc)
1. PromQL: `sum by (route, status_code, revision) (rate(http_requests_total{job="freshmart",status_code=~"5.."}[5m]))` — trang nào, bản nào?
2. LogQL: `{service="app", level="error"}` — đọc `msg` (có stack trace).
3. PromQL: `pg_up`.

## Nguyên nhân thường gặp
- Database lỗi (xem PostgresDown). Lỗi code ở một route sau khi deploy. Máy quá tải.

## Hướng xử lý (người vận hành làm tay)
- Lỗi bắt đầu ngay sau `revision` mới: quay lại task definition trước đó.
- Do database: xử lý database trước.
