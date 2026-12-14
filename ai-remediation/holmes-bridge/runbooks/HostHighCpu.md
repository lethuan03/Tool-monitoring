# HostHighCpu — CPU máy ECS trên 90%

## Điều tra trước (chỉ đọc)
1. PromQL: `rate(process_cpu_seconds_total{job="freshmart"}[1m])` — web hay tiến trình khác?
2. PromQL: tốc độ request.

## Nguyên nhân thường gặp
- Lượng truy cập tăng. Đang deploy blue/green (hai bản cùng chạy).

## Hướng xử lý (người vận hành làm tay)
- Chờ nếu đang deploy; nếu không, tăng cỡ máy hoặc số máy.
