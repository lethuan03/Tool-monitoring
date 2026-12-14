# Hệ thống Fresh Mart — bản đồ cho AI (đọc kỹ trước khi điều tra)

## Chuỗi phụ thuộc (gốc → ngọn)
RDS PostgreSQL → web Fresh Mart (Node.js/Express :3000, container `app` trên ECS EC2) ← ALB ← khách.
Triển khai: GitHub Actions → ECR → CodeDeploy blue/green (cluster `ECS_AWS_lab`, service `freshmart-bg-service`, vùng ap-southeast-1).
Một agent trên máy ECS đẩy log và số liệu về máy monitoring (nơi bạn đang chạy).
- RDS lỗi ⇒ web trả 5xx; `PostgresDown` bật. Tìm nguyên nhân ở database trước.
- Mất tín hiệu từ máy ECS (`AgentDown`) KHÔNG chứng minh web chết: có thể chỉ agent hoặc mạng giám sát lỗi.

## Số liệu và log
| Nguồn | Job Prometheus | Số liệu chính |
| ----- | -------------- | ------------- |
| web | `freshmart` (nhãn `revision`, `instance`) | `http_requests_total{route,status_code}`, `http_request_duration_seconds_bucket`, `process_resident_memory_bytes` |
| máy ECS | `node` | `node_cpu_seconds_total`, `node_memory_*`, `node_filesystem_*` |
| RDS | `postgres` | `pg_up`, `pg_stat_database_numbackends`, `pg_settings_max_connections` |
Log web trong Loki: nhãn `service="app"`, `level` (error/warn/info), `status`, `container`, `revision`. Dòng JSON có `route`, `path`, `duration_ms`, `msg`.
RDS và ALB KHÔNG có log ở đây.

## Điều trông lạ nhưng BÌNH THƯỜNG
- Đang deploy blue/green thì có HAI container, hai `revision` cùng lúc.
- `revision` mới xuất hiện ngay trước khi lỗi bắt đầu ⇒ nghi bản deploy đó; so lỗi theo `revision` để kiểm chứng.
- `route="unmatched"` với 404 thường là bot dò đường dẫn, không phải lỗi web.

## Cách điều tra tiết kiệm bước
1. `ALERTS{alertstate="firing"}` và `up` cho biết phần nào mất.
2. LogQL `{service="app", level="error"}` 15 phút gần nhất.
3. So `sum by (revision, route, status_code) (rate(http_requests_total{job="freshmart"}[5m]))`.

## Giới hạn hành động
- Bạn KHÔNG có lệnh nào tác động lên Fresh Mart, ECS hay RDS: các công cụ container chỉ thấy máy monitoring. Đừng đề xuất `restart_container` cho web.
- Cần khởi động lại web hoặc quay lại bản cũ: nêu rõ người vận hành làm trên AWS (dừng task để ECS tạo task mới, hoặc deploy lại task definition trước đó).
- Không bao giờ đụng: `ecommerce-holmes-bridge`, `ecommerce-remediator`, `ecommerce-docker-proxy`.
