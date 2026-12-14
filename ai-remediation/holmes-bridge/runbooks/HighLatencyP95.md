# HighLatencyP95 — web phản hồi chậm

## Điều tra trước (chỉ đọc)
1. PromQL: `histogram_quantile(0.95, sum by (le, route) (rate(http_request_duration_seconds_bucket{job="freshmart",route!="static"}[5m])))`.
2. LogQL: `{service="app"} | duration_ms > 1000`.
3. PromQL: CPU máy ECS và số kết nối PostgreSQL.

## Nguyên nhân thường gặp
- Truy vấn chậm ở một trang. RDS quá tải. Máy ECS hết CPU.

## Hướng xử lý (người vận hành làm tay)
- Nêu trang chậm nhất và bằng chứng để người vận hành sửa truy vấn hoặc nâng cấu hình.
