# AgentDown — mất tín hiệu từ máy ECS

## Điều tra trước (chỉ đọc)
1. PromQL: `up` — còn job nào trong `freshmart`, `node`, `postgres`?
2. LogQL: `{service="app"}` — log cuối cùng nhận được lúc nào?

## Nguyên nhân thường gặp
- Máy EC2 tắt hoặc bị thay. Container agent `fm-alloy` dừng. Security group chặn cổng 9090/3100 tới máy monitoring.

## Hướng xử lý (người vận hành làm tay)
- Kiểm tra EC2 của cluster `ECS_AWS_lab` và web còn mở được không.
- Trên máy ECS: `docker logs fm-alloy`; chạy lại `run-agent.sh` nếu máy mới.
